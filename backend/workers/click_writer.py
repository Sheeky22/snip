import asyncio

import aio_pika
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session
import os

from db import engine
from models import Click
from queueing.events import ClickEvent
from queueing.rabbitmq import (
    DLQ_KEY,
    MAX_ATTEMPTS,
    RETRY_KEY,
    WORK_QUEUE,
    close_publisher,
    declare_topology,
    publish_raw,
)
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://snip:snipdev@localhost:5672")


BATCH_SIZE = 200
BATCH_WAIT_SECONDS = 1


def write_click_batch(events: list[ClickEvent]) -> None:
    rows = [event.database_row() for event in events]
    with Session(engine) as session:
        statement = insert(Click.__table__).values(rows).on_conflict_do_nothing(index_elements=["id"])
        session.execute(statement)
        session.commit()


async def ack(message, event: ClickEvent) -> None:
    await message.ack()
    print(f"[worker] acknowledged click={event.click_id} link={event.link_id}", flush=True)


async def retry_message(exchange, message, event: ClickEvent | None, reason: str) -> None:
    headers = dict(message.headers or {})
    attempts = int(headers.get("x-retry-count", 0)) + 1
    headers["x-retry-count"] = attempts
    route = DLQ_KEY if attempts >= MAX_ATTEMPTS else RETRY_KEY
    click_id = str(event.click_id) if event else (message.message_id or "unknown")
    link_id = str(event.link_id) if event else "unknown"
    try:
        confirmation = await publish_raw(route, message.body, message.message_id or click_id, headers)
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm retry message")
        await message.ack()
        if route == DLQ_KEY:
            print(f"[worker] sent click={click_id} link={link_id} to DLQ after {attempts} failures: {reason}", flush=True)
        else:
            print(f"[worker] retry {attempts}/{MAX_ATTEMPTS} scheduled for click={click_id} link={link_id}: {reason}", flush=True)
    except Exception as exc:
        print(f"[worker] retry publish failed click={click_id}; requeueing original: {exc}", flush=True)
        await message.nack(requeue=True)


async def handle_batch(exchange, messages) -> None:
    print(f"[worker] writing batch size={len(messages)}", flush=True)
    events = []
    valid_messages = []
    for message in messages:
        try:
            event = ClickEvent.model_validate_json(message.body)
            events.append(event)
            valid_messages.append((message, event))
        except Exception as exc:
            print(f"[worker] invalid message id={message.message_id}: {exc}", flush=True)
            await retry_message(exchange, message, None, "invalid click event")

    if not events:
        return
    try:
        await asyncio.to_thread(write_click_batch, events)
        print(f"[worker] database committed batch size={len(events)}", flush=True)
        for message, event in valid_messages:
            await ack(message, event)
    except Exception as exc:
        print(f"[worker] database batch failed size={len(events)}: {exc}", flush=True)
        for message, event in valid_messages:
            await retry_message(exchange, message, event, "database batch failed")


async def run_worker() -> None:
    print("[worker] connecting to RabbitMQ", flush=True)
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=BATCH_SIZE)
    exchange, work_queue = await declare_topology(channel)
    incoming = asyncio.Queue()

    async def receive(message):
        print(f"[worker] received message={message.message_id}", flush=True)
        await incoming.put(message)

    await work_queue.consume(receive, no_ack=False)
    print(f"[worker] listening queue={WORK_QUEUE}; batch={BATCH_SIZE}", flush=True)
    batch = []
    try:
        while True:
            try:
                message = await asyncio.wait_for(
                    incoming.get(), timeout=BATCH_WAIT_SECONDS if batch else None
                )
            except asyncio.TimeoutError:
                await handle_batch(exchange, batch)
                batch.clear()
                continue
            batch.append(message)
            if len(batch) >= BATCH_SIZE:
                await handle_batch(exchange, batch)
                batch.clear()
    finally:
        print("[worker] stopping; unacknowledged messages will return to the queue", flush=True)
        await connection.close()
        await close_publisher()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("[worker] stopped", flush=True)
