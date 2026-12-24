import asyncio

import aio_pika
from sqlmodel import Session

from emailService import deliver_magic_link_email, deliver_notification_email, deliver_otp_email, deliver_report_ready_email
from db import engine
from models import User
from notificationPreferences import email_enabled
from queueing.events import EmailEvent, NotificationEvent
from queueing.rabbitmq import (
    EMAIL_DLQ_KEY,
    EMAIL_EXCHANGE,
    EMAIL_LEGACY_QUEUE,
    EMAIL_QUEUE,
    EMAIL_RETRY_KEYS,
    RABBITMQ_URL,
    close_publisher,
    declare_topology,
    publish_raw,
)

MAX_RETRIES = len(EMAIL_RETRY_KEYS)


async def deliver(event: EmailEvent) -> None:
    if event.kind == "otp" and event.otp is not None and event.expiry_minutes is not None:
        await deliver_otp_email(event.to_email, event.otp, event.expiry_minutes)
        return
    if event.kind == "magic_link" and event.link is not None and event.purpose is not None and event.expiry_minutes is not None:
        await deliver_magic_link_email(
            event.to_email,
            event.link,
            event.purpose,
            event.expiry_minutes,
            event.note,
        )
        return
    if event.kind == "report_ready" and event.link is not None and event.expiry_minutes is not None:
        await deliver_report_ready_email(event.to_email, event.link, event.expiry_minutes)
        return
    raise ValueError(f"Unsupported email event kind={event.kind}")


async def retry(message, event: EmailEvent | None, reason: str) -> None:
    headers = dict(message.headers or {})
    retries = int(headers.get("x-email-retries", 0))
    route = EMAIL_RETRY_KEYS[retries] if retries < MAX_RETRIES else EMAIL_DLQ_KEY
    headers["x-email-retries"] = retries + 1
    try:
        confirmation = await publish_raw(
            route,
            message.body,
            message.message_id or "email:unknown",
            headers,
            exchange_name=EMAIL_EXCHANGE,
            priority=message.priority,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm retry message")
        await message.ack()
        destination = f"retry={retries + 1}/{MAX_RETRIES}" if retries < MAX_RETRIES else "DLQ"
        print(f"[email] {destination} scheduled to={event.to_email if event else 'unknown'} reason={reason}", flush=True)
    except Exception as exc:
        print(f"[email] retry publish failed: {type(exc).__name__}; requeueing", flush=True)
        await message.nack(requeue=True)


async def process(message) -> None:
    try:
        event = NotificationEvent.model_validate_json(message.body)
    except Exception:
        event = None
    if event is not None:
        if not event.email_subject or not event.email_body:
            await message.ack()
            print(f"[email] no email requested for event={event.event_type}; acknowledged", flush=True)
            return
        try:
            with Session(engine) as session:
                targets = [
                    user for user_id in event.recipient_ids
                    if (user := session.get(User, user_id)) is not None
                    and email_enabled(session, user_id, event.event_type)
                ]
            for user in targets:
                await deliver_notification_email(user.email, event.email_subject, event.email_body)
            await message.ack()
            print(f"[email] event email processed type={event.event_type} recipients={len(targets)}", flush=True)
        except Exception as exc:
            print(f"[email] event email failed type={event.event_type}: {type(exc).__name__}", flush=True)
            await retry(message, None, type(exc).__name__)
        return

    try:
        event = EmailEvent.model_validate_json(message.body)
    except Exception as exc:
        print(f"[email] invalid message id={message.message_id}: {type(exc).__name__}", flush=True)
        await retry(message, None, "invalid email event")
        return

    print(f"[email] sending kind={event.kind} to={event.to_email}", flush=True)
    try:
        await deliver(event)
        await message.ack()
        print(f"[email] sent and acknowledged kind={event.kind} to={event.to_email}", flush=True)
    except Exception as exc:
        print(f"[email] send failed kind={event.kind} to={event.to_email}: {type(exc).__name__}", flush=True)
        await retry(message, event, type(exc).__name__)


async def run_worker() -> None:
    print("[email] connecting to RabbitMQ", flush=True)
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=10)
    await declare_topology(channel)
    queue = await channel.get_queue(EMAIL_QUEUE)
    legacy_queue = await channel.get_queue(EMAIL_LEGACY_QUEUE)
    incoming = asyncio.Queue()

    async def receive(message):
        print(f"[email] received message={message.message_id}", flush=True)
        await incoming.put(message)

    await queue.consume(receive, no_ack=False)
    await legacy_queue.consume(receive, no_ack=False)
    print(f"[email] listening queues={EMAIL_QUEUE},{EMAIL_LEGACY_QUEUE}", flush=True)
    try:
        while True:
            await process(await incoming.get())
    finally:
        print("[email] stopping; unacknowledged messages return to the queue", flush=True)
        await connection.close()
        await close_publisher()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("[email] worker stopped", flush=True)
