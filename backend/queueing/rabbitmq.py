import asyncio
import os
from datetime import datetime, timedelta, timezone

import aio_pika
from aio_pika import ExchangeType, Message

from queueing.events import EmailEvent, NotificationEvent, ReportBuildEvent, ShareExpiringEvent, TrashEraseEvent

EXCHANGE_NAME = "snip.clicks"
WORK_QUEUE = "clicks.write"
RETRY_QUEUE = "clicks.retry"
DLQ_QUEUE = "clicks.write.dlq"
WORK_KEY = "clicks.write"
RETRY_KEY = "clicks.retry"
DLQ_KEY = "clicks.write.dlq"
MAX_ATTEMPTS = 5
RETRY_DELAY_MS = 2000
TRASH_EXCHANGE = "snip.trash"
TRASH_DELAY_QUEUE = "trash.delay"
TRASH_ERASE_QUEUE = "trash.erase"
TRASH_RETRY_QUEUE = "trash.erase.retry"
TRASH_DLQ_QUEUE = "trash.erase.dlq"
TRASH_DELAY_KEY = "trash.delay"
TRASH_ERASE_KEY = "trash.erase"
TRASH_RETRY_KEY = "trash.erase.retry"
TRASH_DLQ_KEY = "trash.erase.dlq"
EMAIL_EXCHANGE = "snip.events"
EMAIL_LEGACY_QUEUE = "email.send"
EMAIL_QUEUE = "email.send.v2"
EMAIL_RETRY_10S_QUEUE = "email.retry.10s"
EMAIL_RETRY_1M_QUEUE = "email.retry.1m"
EMAIL_RETRY_10M_QUEUE = "email.retry.10m"
EMAIL_DLQ_QUEUE = "email.send.dlq"
EMAIL_KEY = "email.send"
EMAIL_RETRY_KEYS = ("email.retry.10s", "email.retry.1m", "email.retry.10m")
EMAIL_RETRY_DELAYS_MS = (10_000, 60_000, 600_000)
EMAIL_DLQ_KEY = "email.send.dlq"
NOTIFICATION_QUEUE = "notify.inapp"
NOTIFICATION_RETRY_KEYS = ("notify.inapp.retry.30s", "notify.inapp.retry.2m", "notify.inapp.retry.10m")
NOTIFICATION_RETRY_DELAYS_MS = (30_000, 120_000, 600_000)
NOTIFICATION_DLQ_QUEUE = "notify.inapp.dlq"
NOTIFICATION_KEYS = (
    "link.shared", "share.expiring", "report.ready", "link.spike",
    "link.updated", "link.deleted", "user.disabled",
)
SHARE_EXPIRING_DELAY_QUEUE = "share.expiring.delay"
REPORT_EXCHANGE = ""
REPORT_BUILD_QUEUE = "reports.build"
REPORT_RETRY_30S_QUEUE = "reports.retry.30s"
REPORT_RETRY_2M_QUEUE = "reports.retry.2m"
REPORT_RETRY_10M_QUEUE = "reports.retry.10m"
REPORT_DLQ_QUEUE = "reports.build.dlq"
REPORT_RETRY_KEYS = (REPORT_RETRY_30S_QUEUE, REPORT_RETRY_2M_QUEUE, REPORT_RETRY_10M_QUEUE)
REPORT_RETRY_DELAYS_MS = (30_000, 120_000, 600_000)
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://snip:snipdev@localhost:5672")

_connection = None
_channel = None
_exchanges = {}
_lock = asyncio.Lock()


async def declare_topology(channel):
    exchange = await channel.declare_exchange(EXCHANGE_NAME, ExchangeType.DIRECT, durable=True)
    work = await channel.declare_queue(WORK_QUEUE, durable=True)
    retry = await channel.declare_queue(
        RETRY_QUEUE,
        durable=True,
        arguments={
            "x-message-ttl": RETRY_DELAY_MS,
            "x-dead-letter-exchange": EXCHANGE_NAME,
            "x-dead-letter-routing-key": WORK_KEY,
        },
    )
    dlq = await channel.declare_queue(DLQ_QUEUE, durable=True)
    await work.bind(exchange, routing_key=WORK_KEY)
    await retry.bind(exchange, routing_key=RETRY_KEY)
    await dlq.bind(exchange, routing_key=DLQ_KEY)

    trash_exchange = await channel.declare_exchange(TRASH_EXCHANGE, ExchangeType.DIRECT, durable=True)
    trash_delay = await channel.declare_queue(
        TRASH_DELAY_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": TRASH_EXCHANGE,
            "x-dead-letter-routing-key": TRASH_ERASE_KEY,
        },
    )
    trash_erase = await channel.declare_queue(TRASH_ERASE_QUEUE, durable=True)
    trash_retry = await channel.declare_queue(
        TRASH_RETRY_QUEUE,
        durable=True,
        arguments={
            "x-message-ttl": RETRY_DELAY_MS,
            "x-dead-letter-exchange": TRASH_EXCHANGE,
            "x-dead-letter-routing-key": TRASH_ERASE_KEY,
        },
    )
    trash_dlq = await channel.declare_queue(TRASH_DLQ_QUEUE, durable=True)
    await trash_delay.bind(trash_exchange, routing_key=TRASH_DELAY_KEY)
    await trash_erase.bind(trash_exchange, routing_key=TRASH_ERASE_KEY)
    await trash_retry.bind(trash_exchange, routing_key=TRASH_RETRY_KEY)
    await trash_dlq.bind(trash_exchange, routing_key=TRASH_DLQ_KEY)

    email_exchange = await channel.declare_exchange(EMAIL_EXCHANGE, ExchangeType.TOPIC, durable=True)
    legacy_email_queue = await channel.declare_queue(EMAIL_LEGACY_QUEUE, durable=True)
    for pattern in ("email.send", "user.*", "password.*", "report.ready"):
        await legacy_email_queue.unbind(email_exchange, routing_key=pattern)
    email_queue = await channel.declare_queue(EMAIL_QUEUE, durable=True, arguments={"x-max-priority": 10})
    email_dlq = await channel.declare_queue(EMAIL_DLQ_QUEUE, durable=True)
    for pattern in ("email.send", "user.otp", "user.invited", "password.reset_requested", "report.ready", "link.shared", "link.spike"):
        await email_queue.bind(email_exchange, routing_key=pattern)
    await email_dlq.bind(email_exchange, routing_key=EMAIL_DLQ_KEY)
    for queue_name, routing_key, delay_ms in zip(
        (EMAIL_RETRY_10S_QUEUE, EMAIL_RETRY_1M_QUEUE, EMAIL_RETRY_10M_QUEUE),
        EMAIL_RETRY_KEYS,
        EMAIL_RETRY_DELAYS_MS,
    ):
        retry_queue = await channel.declare_queue(
            queue_name,
            durable=True,
            arguments={
                "x-message-ttl": delay_ms,
                "x-dead-letter-exchange": EMAIL_EXCHANGE,
                "x-dead-letter-routing-key": EMAIL_KEY,
            },
        )
        await retry_queue.bind(email_exchange, routing_key=routing_key)

    notification_queue = await channel.declare_queue(NOTIFICATION_QUEUE, durable=True)
    notification_dlq = await channel.declare_queue(NOTIFICATION_DLQ_QUEUE, durable=True)
    await notification_queue.bind(email_exchange, routing_key="notify.inapp")
    for routing_key in NOTIFICATION_KEYS:
        await notification_queue.bind(email_exchange, routing_key=routing_key)
    await notification_dlq.bind(email_exchange, routing_key=NOTIFICATION_DLQ_QUEUE)
    for queue_name, delay_ms in zip(NOTIFICATION_RETRY_KEYS, NOTIFICATION_RETRY_DELAYS_MS):
        retry_queue = await channel.declare_queue(
            queue_name,
            durable=True,
            arguments={
                "x-message-ttl": delay_ms,
                "x-dead-letter-exchange": EMAIL_EXCHANGE,
                "x-dead-letter-routing-key": "notify.inapp",
            },
        )
        await retry_queue.bind(email_exchange, routing_key=queue_name)
    await channel.declare_queue(
        SHARE_EXPIRING_DELAY_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": EMAIL_EXCHANGE,
            "x-dead-letter-routing-key": "share.expiring",
        },
    )

    await channel.declare_queue(REPORT_BUILD_QUEUE, durable=True)
    await channel.declare_queue(REPORT_DLQ_QUEUE, durable=True)
    for queue_name, delay_ms in zip(REPORT_RETRY_KEYS, REPORT_RETRY_DELAYS_MS):
        await channel.declare_queue(
            queue_name,
            durable=True,
            arguments={
                "x-message-ttl": delay_ms,
                "x-dead-letter-exchange": REPORT_EXCHANGE,
                "x-dead-letter-routing-key": REPORT_BUILD_QUEUE,
            },
        )
    return exchange, work


async def _publisher():
    global _connection, _channel, _exchanges
    async with _lock:
        if _channel and not _channel.is_closed and _exchanges:
            return _exchanges
        _connection = await aio_pika.connect_robust(RABBITMQ_URL, timeout=2)
        _channel = await _connection.channel(publisher_confirms=True)
        click_exchange, _ = await declare_topology(_channel)
        _exchanges[EXCHANGE_NAME] = click_exchange
        _exchanges[TRASH_EXCHANGE] = await _channel.get_exchange(TRASH_EXCHANGE)
        _exchanges[EMAIL_EXCHANGE] = await _channel.get_exchange(EMAIL_EXCHANGE)
        _exchanges[REPORT_EXCHANGE] = _channel.default_exchange
        return _exchanges


async def publish_raw(
    routing_key: str,
    body: bytes,
    message_id: str,
    headers: dict | None = None,
    exchange_name: str = EXCHANGE_NAME,
    expiration: timedelta | None = None,
    priority: int | None = None,
):
    exchanges = await _publisher()
    exchange = exchanges[exchange_name]
    return await exchange.publish(
        Message(
            body=body,
            message_id=message_id,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            headers=headers or {},
            expiration=expiration,
            priority=priority,
        ),
        routing_key=routing_key,
        mandatory=True,
    )


async def publish_click(event) -> bool:
    print(f"[queue] publishing click={event.click_id} link={event.link_id} route={WORK_KEY}", flush=True)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(WORK_KEY, event.model_dump_json().encode(), str(event.click_id)),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm the click message")
        print(f"[queue] broker confirmed click={event.click_id} link={event.link_id}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] publish failed click={event.click_id} link={event.link_id}: {type(exc).__name__}", flush=True)
        return False


async def publish_trash(event: TrashEraseEvent) -> bool:
    message_id = f"trash:{event.link_id}:{event.trashed_at.isoformat()}"
    erase_at = event.trashed_at + timedelta(days=30)
    delay_ms = int((erase_at - datetime.now(timezone.utc)).total_seconds() * 1000)
    routing_key = TRASH_DELAY_KEY if delay_ms > 0 else TRASH_ERASE_KEY
    expiration = timedelta(milliseconds=delay_ms) if delay_ms > 0 else None
    print(f"[queue] scheduling permanent erase link={event.link_id} delay_ms={max(0, delay_ms)}", flush=True)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(
                routing_key,
                event.model_dump_json().encode(),
                message_id,
                exchange_name=TRASH_EXCHANGE,
                expiration=expiration,
            ),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm the trash message")
        print(f"[queue] broker confirmed delayed erase link={event.link_id}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] could not schedule erase link={event.link_id}: {type(exc).__name__}", flush=True)
        return False


async def publish_email(event: EmailEvent) -> bool:
    print(f"[queue] publishing email kind={event.kind} to={event.to_email} route={event.routing_key}", flush=True)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(
                event.routing_key,
                event.model_dump_json().encode(),
                f"email:{event.kind}:{event.to_email}:{asyncio.get_running_loop().time()}",
                exchange_name=EMAIL_EXCHANGE,
                priority=event.priority,
            ),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm the email message")
        print(f"[queue] broker confirmed email route={event.routing_key} to={event.to_email}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] email publish failed route={event.routing_key} to={event.to_email}: {type(exc).__name__}", flush=True)
        return False


async def publish_notification(event: NotificationEvent) -> bool:
    print(f"[queue] publishing event={event.event_type} id={event.event_id} recipients={len(event.recipient_ids)}", flush=True)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(
                event.event_type,
                event.model_dump_json().encode(),
                f"event:{event.event_id}",
                exchange_name=EMAIL_EXCHANGE,
                priority=event.email_priority,
            ),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm notification event")
        print(f"[queue] broker confirmed event={event.event_type} id={event.event_id}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] event publish failed type={event.event_type}: {type(exc).__name__}", flush=True)
        return False


async def publish_share_expiring(event: ShareExpiringEvent) -> bool:
    delay = event.expected_expires_at - datetime.now(timezone.utc) - timedelta(days=1)
    if delay.total_seconds() <= 0:
        return await publish_notification(event.notification)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(
                SHARE_EXPIRING_DELAY_QUEUE,
                event.model_dump_json().encode(),
                f"share-expiring:{event.share_id}:{event.expected_expires_at.isoformat()}",
                exchange_name=REPORT_EXCHANGE,
                expiration=delay,
            ),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm share expiry schedule")
        print(f"[queue] scheduled share-expiring share={event.share_id} delay_seconds={int(delay.total_seconds())}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] share-expiring schedule failed share={event.share_id}: {type(exc).__name__}", flush=True)
        return False


async def publish_report(event: ReportBuildEvent) -> bool:
    print(f"[queue] publishing report build report={event.report_id} route={REPORT_BUILD_QUEUE}", flush=True)
    try:
        confirmation = await asyncio.wait_for(
            publish_raw(
                REPORT_BUILD_QUEUE,
                event.model_dump_json().encode(),
                f"report:{event.report_id}",
                exchange_name=REPORT_EXCHANGE,
            ),
            timeout=2.5,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm report message")
        print(f"[queue] broker confirmed report build report={event.report_id}", flush=True)
        return True
    except Exception as exc:
        print(f"[queue] report publish failed report={event.report_id}: {type(exc).__name__}", flush=True)
        return False


async def close_publisher():
    global _connection, _channel, _exchanges
    if _connection and not _connection.is_closed:
        await _connection.close()
        print("[queue] publisher connection closed", flush=True)
    _connection = _channel = None
    _exchanges = {}
