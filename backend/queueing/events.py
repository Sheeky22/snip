from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class ClickEvent(BaseModel):
    click_id: UUID
    link_id: UUID
    clicked_at: datetime
    referrer: str | None = None
    device: str | None = None
    ip_hash: str | None = None

    def database_row(self) -> dict:
        return {
            "id": self.click_id,
            "link_id": self.link_id,
            "clicked_at": self.clicked_at,
            "referrer": self.referrer,
            "device": self.device,
            "ip_hash": self.ip_hash,
        }


class TrashEraseEvent(BaseModel):
    link_id: UUID
    trashed_at: datetime


class EmailEvent(BaseModel):
    kind: str
    to_email: str
    otp: str | None = None
    expiry_minutes: int | None = None
    link: str | None = None
    purpose: str | None = None
    note: str | None = None
    routing_key: str
    priority: int = 5


class ReportBuildEvent(BaseModel):
    report_id: UUID


class NotificationEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: str
    recipient_ids: list[UUID]
    title: str
    body: str
    metadata: dict = Field(default_factory=dict)
    email_subject: str | None = None
    email_body: str | None = None
    email_priority: int = 5


class ShareExpiringEvent(BaseModel):
    notification: NotificationEvent
    share_id: UUID
    expected_expires_at: datetime
