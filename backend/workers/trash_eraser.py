import asyncio
from datetime import datetime, timezone

import aio_pika
from sqlmodel import Session, delete, select

from db import engine
from linkStorage import delete_qr
from linkCache import delete_link_cache
from models import Click, Link, LinkShare
from queueing.events import TrashEraseEvent
from queueing.rabbitmq import (
    MAX_ATTEMPTS,
    TRASH_DLQ_KEY,
    TRASH_ERASE_QUEUE,
    TRASH_EXCHANGE,
    TRASH_RETRY_KEY,
    RABBITMQ_URL,
    close_publisher,
    declare_topology,
    publish_raw,
    publish_trash,
)


def erase_link(event: TrashEraseEvent) -> tuple[str, str | None]:
    with Session(engine) as session:
        link = session.exec(
            select(Link).where(Link.link_id == event.link_id).with_for_update()
        ).first()
        if not link:
            return "missing", None
        if link.trashed_at is None or link.trashed_at != event.trashed_at:
            return "restored-or-retrashed", None

        # Delete S3 first; delete_object is idempotent, so a DB retry is safe.
        short_code = link.short_code
        delete_qr(link.qr_url)
        session.exec(delete(Click).where(Click.link_id == link.link_id))
        session.exec(delete(LinkShare).where(LinkShare.link_id == link.link_id))
        session.delete(link)
        session.commit()
        return "erased", short_code


async def retry_message(message, event: TrashEraseEvent | None, reason: str) -> None:
    headers = dict(message.headers or {})
    attempts = int(headers.get("x-retry-count", 0)) + 1
    headers["x-retry-count"] = attempts
    route = TRASH_DLQ_KEY if attempts >= MAX_ATTEMPTS else TRASH_RETRY_KEY
    link_id = str(event.link_id) if event else (message.message_id or "unknown")
    try:
        confirmation = await publish_raw(
            route,
            message.body,
            message.message_id or f"trash:{link_id}",
            headers,
            exchange_name=TRASH_EXCHANGE,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm retry message")
        await message.ack()
        if route == TRASH_DLQ_KEY:
            print(f"[trash] sent link={link_id} to DLQ after {attempts} failures: {reason}", flush=True)
        else:
            print(f"[trash] retry {attempts}/{MAX_ATTEMPTS} scheduled link={link_id}: {reason}", flush=True)
    except Exception as exc:
        print(f"[trash] retry publish failed link={link_id}: {type(exc).__name__}; requeueing", flush=True)
        await message.nack(requeue=True)


async def process(message) -> None:
    try:
        event = TrashEraseEvent.model_validate_json(message.body)
    except Exception as exc:
        print(f"[trash] invalid delayed message id={message.message_id}: {type(exc).__name__}", flush=True)
        await retry_message(message, None, "invalid trash event")
        return

    print(f"[trash] erase request received link={event.link_id}", flush=True)
    try:
        result, short_code = await asyncio.to_thread(erase_link, event)
        if result == "erased":
            if short_code:
                await delete_link_cache(short_code)
            print(f"[trash] permanently erased link={event.link_id} and its click/share/QR data", flush=True)
        else:
            print(f"[trash] skipped erase link={event.link_id}; current state={result}", flush=True)
        await message.ack()
        print(f"[trash] acknowledged erase message link={event.link_id}", flush=True)
    except Exception as exc:
        print(f"[trash] erase failed link={event.link_id}: {type(exc).__name__}", flush=True)
        await retry_message(message, event, "permanent erase failed")


async def schedule_existing_trash() -> None:
    with Session(engine) as session:
        link_ids = session.exec(
            select(Link.link_id).where(
                Link.trashed_at != None,
                Link.erase_scheduled_at == None,
            )
        ).all()
    for link_id in link_ids:
        with Session(engine) as session:
            link = session.exec(
                select(Link).where(Link.link_id == link_id).with_for_update()
            ).first()
            if not link or link.trashed_at is None or link.erase_scheduled_at is not None:
                continue
            event = TrashEraseEvent(link_id=link.link_id, trashed_at=link.trashed_at)
            if await publish_trash(event):
                link.erase_scheduled_at = datetime.now(timezone.utc)
                session.add(link)
                session.commit()
                print(f"[trash] scheduled existing trashed link={link.link_id}", flush=True)
            else:
                session.rollback()
                print(f"[trash] could not schedule existing trashed link={link.link_id}", flush=True)


async def run_worker() -> None:
    print("[trash] connecting to RabbitMQ", flush=True)
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=20)
    await declare_topology(channel)
    await schedule_existing_trash()
    queue = await channel.get_queue(TRASH_ERASE_QUEUE)
    incoming = asyncio.Queue()

    async def receive(message):
        print(f"[trash] received delayed message={message.message_id}", flush=True)
        await incoming.put(message)

    await queue.consume(receive, no_ack=False)
    print(f"[trash] listening queue={TRASH_ERASE_QUEUE}", flush=True)
    try:
        while True:
            await process(await incoming.get())
    finally:
        print("[trash] stopping; unacknowledged messages return to the queue", flush=True)
        await connection.close()
        await close_publisher()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("[trash] worker stopped", flush=True)
