import asyncio
import csv
from collections import Counter
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
from uuid import UUID, uuid5, NAMESPACE_URL

import aio_pika
from sqlmodel import Session, select

from db import engine
from models import Click, Link, LinkShare, Report, User, Workspace, WorkspaceMembers, WorkspaceRoleStatus
from queueing.events import NotificationEvent, ReportBuildEvent
from queueing.rabbitmq import (
    REPORT_BUILD_QUEUE,
    REPORT_DLQ_QUEUE,
    REPORT_EXCHANGE,
    REPORT_RETRY_KEYS,
    RABBITMQ_URL,
    close_publisher,
    declare_topology,
    publish_notification,
    publish_raw,
)
from reportStorage import presign_report, upload_report
from oauth import config

MAX_RETRIES = len(REPORT_RETRY_KEYS)
REPORT_DOWNLOAD_SECONDS = 7 * 24 * 60 * 60


def _set_report(report_id: UUID, **values) -> Report | None:
    with Session(engine) as session:
        report = session.get(Report, report_id)
        if not report:
            return None
        for key, value in values.items():
            setattr(report, key, value)
        session.add(report)
        session.commit()
        session.refresh(report)
        return report


def _read_rows(report: Report) -> tuple[str, list[dict]]:
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        workspace = session.get(Workspace, report.workspace_id)
        membership = session.exec(select(WorkspaceMembers).where(
            WorkspaceMembers.workspace_id == report.workspace_id,
            WorkspaceMembers.user_id == report.requested_by,
            WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
        )).first()
        if not workspace or workspace.deleted_at or workspace.tenant_id != report.tenant_id or not membership:
            raise PermissionError("Workspace access is no longer available.")

        links = session.exec(select(Link).where(
            Link.workspace_id == report.workspace_id,
            Link.trashed_at == None,
        )).all()
        visible = {link.link_id: link for link in links}
        shares = session.exec(
            select(Link, Workspace)
            .join(LinkShare, LinkShare.link_id == Link.link_id)
            .join(Workspace, Workspace.id == Link.workspace_id)
            .where(
                LinkShare.user_id == report.requested_by,
                LinkShare.revoked_at == None,
                LinkShare.expires_at > now,
                Workspace.tenant_id == report.tenant_id,
                Workspace.deleted_at == None,
                Link.trashed_at == None,
            )
        ).all()
        for link, _ in shares:
            visible[link.link_id] = link
        if not visible:
            return workspace.workspace_name, []

        click_rows = session.exec(
            select(Click, Link, Workspace)
            .join(Link, Link.link_id == Click.link_id)
            .join(Workspace, Workspace.id == Link.workspace_id)
            .where(
                Link.link_id.in_(list(visible)),
                Click.clicked_at >= report.start_at,
                Click.clicked_at <= report.end_at,
            )
            .order_by(Click.clicked_at)
        ).all()
        results = []
        for click, link, link_workspace in click_rows:
            if link.link_id in visible:
                results.append({
                    "clicked_at": click.clicked_at,
                    "short_url": f"{config.BASE_URL.rstrip('/')}/r/{link.short_code}",
                    "destination_url": link.destination_url,
                    "workspace": link_workspace.workspace_name,
                    "referrer": click.referrer or "",
                    "device": click.device or "unknown",
                })
        return workspace.workspace_name, results


def _csv_bytes(rows: list[dict]) -> bytes:
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=("clicked_at", "workspace", "short_url", "destination_url", "referrer", "device"))
    writer.writeheader()
    for row in rows:
        writer.writerow({**row, "clicked_at": row["clicked_at"].isoformat()})
    return output.getvalue().encode("utf-8")


def _pdf_bytes(workspace_name: str, report: Report, rows: list[dict]) -> bytes:
    def escape(value: str) -> str:
        ascii_value = value.encode("ascii", "replace").decode("ascii")
        return ascii_value.replace("\n", " ").replace("\r", " ").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    commands = ["0.12 0.16 0.34 rg", "BT /F1 18 Tf 48 750 Td (Snip link report) Tj ET"]

    def line(text: str, x: int, y: int, size: int = 10, color: str = "0.12 0.16 0.34"):
        commands.append(f"{color} rg BT /F1 {size} Tf {x} {y} Td ({escape(text)}) Tj ET")

    line(workspace_name, 48, 725, 13)
    line(f"Period: {report.start_at:%Y-%m-%d %H:%M UTC} to {report.end_at:%Y-%m-%d %H:%M UTC}", 48, 704)
    line(f"Total clicks: {len(rows)}", 48, 682, 12)
    by_day = Counter(row["clicked_at"].strftime("%m-%d") for row in rows)
    days = sorted(by_day)[-14:]
    line("Clicks by day", 48, 650, 12)
    maximum = max((by_day[day] for day in days), default=1)
    for index, day in enumerate(days):
        x = 56 + index * 35
        height = max(2, int(90 * by_day[day] / maximum))
        commands.extend([f"0.31 0.27 0.88 rg {x} 525 {min(22, height // 2 + 8)} {height} re f"])
        line(day, x - 2, 510, 7, "0.25 0.28 0.36")
    line("Top links", 48, 480, 12)
    per_link = Counter(row["short_url"] for row in rows)
    commands.append("0.88 0.90 0.96 rg 48 456 500 16 re f")
    line("Short URL", 54, 461, 8)
    line("Clicks", 494, 461, 8)
    y = 438
    for short_url, count in per_link.most_common(12):
        line(short_url, 54, y, 8)
        line(str(count), 494, y, 8)
        y -= 17
    line("Recent click details", 48, max(160, y - 12), 12)
    y = max(140, y - 34)
    for row in rows[-12:]:
        if y < 55:
            break
        line(f"{row['clicked_at']:%Y-%m-%d %H:%M} UTC | {row['device']} | {row['referrer'][:55]}", 48, y, 7, "0.25 0.28 0.36")
        y -= 13

    stream = "\n".join(commands).encode("ascii", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(pdf)


def build_report(report_id: UUID) -> UUID | bool | None:
    with Session(engine) as session:
        report = session.exec(select(Report).where(Report.id == report_id).with_for_update()).first()
        if not report:
            raise LookupError("Report record not found.")
        if report.status == "cancelled":
            return False
        if report.status == "ready":
            return report.requested_by
        report.status = "running"
        report.progress = 5
        report.started_at = datetime.now(timezone.utc)
        report.error_message = None
        session.add(report)
        session.commit()
        session.refresh(report)

    workspace_name, rows = _read_rows(report)
    _set_report(report_id, progress=50)
    data = _csv_bytes(rows) if report.format == "csv" else _pdf_bytes(workspace_name, report, rows)
    _set_report(report_id, progress=80)
    object_key = f"reports/{report.tenant_id}/{report.id}.{report.format}"
    content_type = "text/csv; charset=utf-8" if report.format == "csv" else "application/pdf"
    upload_report(object_key, data, content_type)
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        ready = session.exec(select(Report).where(Report.id == report_id).with_for_update()).first()
        if not ready or ready.status == "cancelled":
            return False
        ready.status = "ready"
        ready.progress = 100
        ready.object_key = object_key
        ready.completed_at = now
        ready.expires_at = now + timedelta(days=7)
        ready.error_message = None
        session.add(ready)
        session.commit()
        session.refresh(ready)
    return ready.requested_by if ready else None


async def _failed_job(message, event: ReportBuildEvent | None, exc: Exception) -> None:
    headers = dict(message.headers or {})
    retries = int(headers.get("x-report-retries", 0))
    if retries < MAX_RETRIES:
        headers["x-report-retries"] = retries + 1
        try:
            confirmation = await publish_raw(
                REPORT_RETRY_KEYS[retries],
                message.body,
                message.message_id or "report:unknown",
                headers,
                exchange_name=REPORT_EXCHANGE,
            )
            if confirmation is False:
                raise RuntimeError("RabbitMQ did not confirm report retry")
            await message.ack()
            print(f"[reports] retry {retries + 1}/{MAX_RETRIES} scheduled report={event.report_id if event else 'unknown'}", flush=True)
            return
        except Exception as publish_error:
            print(f"[reports] retry publish failed: {type(publish_error).__name__}; requeueing", flush=True)
            await message.nack(requeue=True)
            return
    if event:
        try:
            with Session(engine) as session:
                report = session.exec(select(Report).where(Report.id == event.report_id).with_for_update()).first()
                if report and report.status != "cancelled":
                    report.status = "failed"
                    report.progress = 0
                    report.error_message = "Report generation failed after three retries. Try again to create a new job."
                    report.completed_at = datetime.now(timezone.utc)
                    session.add(report)
                    session.commit()
        except Exception as status_error:
            print(f"[reports] could not mark report failed id={event.report_id}: {type(status_error).__name__}; requeueing", flush=True)
            await message.nack(requeue=True)
            return
    try:
        confirmation = await publish_raw(
            REPORT_DLQ_QUEUE,
            message.body,
            message.message_id or "report:unknown",
            headers,
            exchange_name=REPORT_EXCHANGE,
        )
        if confirmation is False:
            raise RuntimeError("RabbitMQ did not confirm report DLQ message")
        await message.ack()
        print(f"[reports] failed and moved to DLQ report={event.report_id if event else 'unknown'} reason={type(exc).__name__}", flush=True)
    except Exception as publish_error:
        print(f"[reports] DLQ publish failed: {type(publish_error).__name__}; requeueing", flush=True)
        await message.nack(requeue=True)


async def process(message) -> None:
    try:
        event = ReportBuildEvent.model_validate_json(message.body)
    except Exception as exc:
        print(f"[reports] invalid message id={message.message_id}: {type(exc).__name__}", flush=True)
        await _failed_job(message, None, exc)
        return
    try:
        print(f"[reports] building report={event.report_id}", flush=True)
        requester_id = await asyncio.to_thread(build_report, event.report_id)
        if requester_id is False:
            await message.ack()
            print(f"[reports] cancelled; acknowledged report={event.report_id}", flush=True)
            return
        if requester_id:
            with Session(engine) as session:
                report = session.get(Report, event.report_id)
                user = session.get(User, requester_id)
                workspace = session.get(Workspace, report.workspace_id) if report else None
            if report and report.object_key and user:
                email_body = None
                if report.email_notification:
                    url = presign_report(report.object_key, REPORT_DOWNLOAD_SECONDS)
                    email_body = f"Your {report.format.upper()} report for {workspace.workspace_name if workspace else 'your workspace'} is ready. Download it within 7 days:\n\n{url}"
                notification = NotificationEvent(
                    event_id=uuid5(NAMESPACE_URL, f"report.ready:{event.report_id}"),
                    event_type="report.ready",
                    recipient_ids=[requester_id],
                    title="Report ready",
                    body=f"Your {report.format.upper()} report for {workspace.workspace_name if workspace else 'your workspace'} is ready to download.",
                    metadata={"report_id": str(report.id), "workspace_id": str(report.workspace_id), "format": report.format},
                    email_subject="Your Snip report is ready" if email_body else None,
                    email_body=email_body,
                )
                if not await publish_notification(notification):
                    raise RuntimeError("Could not publish report.ready event")
        await message.ack()
        print(f"[reports] report ready and acknowledged report={event.report_id}", flush=True)
    except Exception as exc:
        print(f"[reports] build failed report={event.report_id}: {type(exc).__name__}", flush=True)
        await _failed_job(message, event, exc)


async def run_worker() -> None:
    print("[reports] connecting to RabbitMQ", flush=True)
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=1)
    await declare_topology(channel)
    queue = await channel.get_queue(REPORT_BUILD_QUEUE)
    incoming = asyncio.Queue()

    async def receive(message):
        print(f"[reports] received message={message.message_id}", flush=True)
        await incoming.put(message)

    await queue.consume(receive, no_ack=False)
    print(f"[reports] listening queue={REPORT_BUILD_QUEUE}; prefetch=1", flush=True)
    try:
        while True:
            await process(await incoming.get())
    finally:
        print("[reports] stopping; unacknowledged reports return to queue", flush=True)
        await connection.close()
        await close_publisher()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("[reports] worker stopped", flush=True)
