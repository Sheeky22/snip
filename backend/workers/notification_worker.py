import asyncio
from datetime import datetime, timezone

import aio_pika
from sqlmodel import Session, select

from db import engine
from models import LinkShare, Notification
from notificationPreferences import in_app_enabled
from queueing.events import NotificationEvent, ShareExpiringEvent
from queueing.rabbitmq import (
    EMAIL_EXCHANGE,
    NOTIFICATION_DLQ_QUEUE,
    NOTIFICATION_QUEUE,
    NOTIFICATION_RETRY_KEYS,
    RABBITMQ_URL,
    close_publisher,
    declare_topology,
    publish_raw,
)

MAX_RETRIES = len(NOTIFICATION_RETRY_KEYS)


def persist_event(event: NotificationEvent) -> int:
    saved = 0
    with Session(engine) as session:
        for user_id in set(event.recipient_ids):
            if not in_app_enabled(session, user_id, event.event_type):
                continue
            duplicate = session.exec(select(Notification.id).where(
                Notification.user_id == user_id,
                Notification.source_event_id == event.event_id,
            )).first()
            if duplicate:
                continue
            session.add(Notification(
                user_id=user_id,
                source_event_id=event.event_id,
                event_type=event.event_type,
                title=event.title,
                body=event.body,
                event_data=event.metadata,
            ))
            saved += 1
        session.commit()
    return saved


def share_is_still_active(event: ShareExpiringEvent) -> bool:
    with Session(engine) as session:
        share = session.get(LinkShare, event.share_id)
        return bool(
            share
            and share.revoked_at is None
            and share.expires_at == event.expected_expires_at
            and share.expires_at > datetime.now(timezone.utc)
        )


async def retry(message, reason: str) -> None:
    headers = dict(message.headers or {})
    retries = int(headers.get("x-notification-retries", 0))
    route = NOTIFICATION_RETRY_KEYS[retries] if retries < MAX_RETRIES else NOTIFICATION_DLQ_QUEUE
    headers["x-notification-retries"] = retries + 1
    try:
        confirmation = await publish_raw(
            route,
            message.body,
            message.message_id or "notification:unknown",
            headers,
            exchange_name=EMAIL_EXCHANGE,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm notification retry")
        await message.ack()
        print(f"[notify] {'DLQ' if retries >= MAX_RETRIES else f'retry {retries + 1}/{MAX_RETRIES}'} scheduled reason={reason}", flush=True)
    except Exception as exc:
        print(f"[notify] retry publish failed: {type(exc).__name__}; requeueing", flush=True)
        await message.nack(requeue=True)


async def process(message) -> None:
    try:
        try:
            delayed = ShareExpiringEvent.model_validate_json(message.body)
            event = delayed.notification
            if not share_is_still_active(delayed):
                await message.ack()
                print(f"[notify] skipped stale share-expiring share={delayed.share_id}", flush=True)
                return
        except Exception:
            event = NotificationEvent.model_validate_json(message.body)
        count = await asyncio.to_thread(persist_event, event)
        await message.ack()
        print(f"[notify] stored event={event.event_type} recipients={count}; acknowledged id={event.event_id}", flush=True)
    except Exception as exc:
        print(f"[notify] event processing failed: {type(exc).__name__}", flush=True)
        await retry(message, type(exc).__name__)


async def run_worker() -> None:
    print("[notify] connecting to RabbitMQ", flush=True)
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=20)
    await declare_topology(channel)
    queue = await channel.get_queue(NOTIFICATION_QUEUE)
    incoming = asyncio.Queue()

    async def receive(message):
        print(f"[notify] received message={message.message_id}", flush=True)
        await incoming.put(message)

    await queue.consume(receive, no_ack=False)
    print(f"[notify] listening queue={NOTIFICATION_QUEUE}", flush=True)
    try:
        while True:
            await process(await incoming.get())
    finally:
        print("[notify] stopping; unacknowledged events return to queue", flush=True)
        await connection.close()
        await close_publisher()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("[notify] worker stopped", flush=True)
