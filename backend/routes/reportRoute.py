from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session, select

from auth import get_current_user
from db import get_session
from models import Report, User, UserRole, Workspace, WorkspaceMembers, WorkspaceRoleStatus
from queueing.events import ReportBuildEvent
from queueing.rabbitmq import publish_report
from reportStorage import presign_report
from schema import JWTPayload, ReportCreate
from rbac import authorize_workspace

router = APIRouter(prefix="/reports", tags=["reports"])


def _visible_report(session: Session, report_id: UUID, payload: JWTPayload) -> Report:
    report = session.get(Report, report_id)
    if not report or report.tenant_id != UUID(payload.tenant_id) or report.requested_by != UUID(payload.id):
        raise HTTPException(404, "Report not found.")
    authorize_workspace(session, report.workspace_id, payload, "reports:read")
    return report


def _report_data(report: Report, session: Session) -> dict:
    workspace = session.get(Workspace, report.workspace_id)
    user = session.get(User, report.requested_by)
    return {
        "id": str(report.id),
        "workspace_id": str(report.workspace_id),
        "workspace_name": workspace.workspace_name if workspace else "Workspace",
        "requested_by": user.name if user else "User",
        "format": report.format,
        "start_at": report.start_at,
        "end_at": report.end_at,
        "status": report.status,
        "progress": report.progress,
        "error_message": report.error_message,
        "created_at": report.created_at,
        "completed_at": report.completed_at,
        "expires_at": report.expires_at,
    }


@router.post("", status_code=202)
async def create_report(
    req: ReportCreate,
    response: Response,
    session: Session = Depends(get_session),
    payload: JWTPayload = Depends(get_current_user),
):
    access = authorize_workspace(session, req.workspace_id, payload, "reports:create")
    workspace = access.workspace
    if req.format not in {"csv", "pdf"}:
        raise HTTPException(422, "Report format must be csv or pdf.")
    if req.start_at.tzinfo is None or req.end_at.tzinfo is None or req.start_at > req.end_at:
        raise HTTPException(422, "Provide a valid timezone-aware date range.")

    report = Report(
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        requested_by=UUID(payload.id),
        format=req.format,
        start_at=req.start_at.astimezone(timezone.utc),
        end_at=req.end_at.astimezone(timezone.utc),
        email_notification=req.email_notification,
    )
    session.add(report)
    session.flush()
    session.commit()
    session.refresh(report)
    if not await publish_report(ReportBuildEvent(report_id=report.id)):
        report.status = "failed"
        report.error_message = "Could not queue report build. Try again."
        session.add(report)
        session.commit()
        raise HTTPException(503, "Could not queue the report. Please try again.")
    response.headers["Location"] = f"/reports/{report.id}"
    return _report_data(report, session)


@router.get("")
def list_reports(session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    if payload.role == UserRole.ADMIN:
        raise HTTPException(403, "Company admins do not have workspace report access.")
    workspace_ids = session.exec(select(WorkspaceMembers.workspace_id).join(
        Workspace, Workspace.id == WorkspaceMembers.workspace_id,
    ).where(
        WorkspaceMembers.user_id == UUID(payload.id),
        WorkspaceMembers.status == WorkspaceRoleStatus.ACTIVE,
        Workspace.deleted_at == None,
        Workspace.tenant_id == UUID(payload.tenant_id),
    )).all()
    if not workspace_ids:
        return []
    reports = session.exec(
        select(Report)
        .where(Report.tenant_id == UUID(payload.tenant_id), Report.requested_by == UUID(payload.id), Report.workspace_id.in_(workspace_ids))
        .order_by(Report.created_at.desc())
        .limit(50)
    ).all()
    return [_report_data(report, session) for report in reports]


@router.get("/{report_id}")
def get_report(report_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    return _report_data(_visible_report(session, report_id, payload), session)


@router.get("/{report_id}/download")
def download_report(report_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    report = _visible_report(session, report_id, payload)
    if report.status != "ready" or not report.object_key:
        raise HTTPException(409, "Report is not ready to download.")
    if not report.expires_at or report.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(410, "This report download has expired.")
    expires_in = max(1, min(7 * 24 * 60 * 60, int((report.expires_at - datetime.now(timezone.utc)).total_seconds())))
    return {"url": presign_report(report.object_key, expires_in), "expires_in": expires_in}


@router.post("/{report_id}/cancel")
def cancel_report(report_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    report = session.exec(select(Report).where(
        Report.id == report_id,
        Report.tenant_id == UUID(payload.tenant_id),
        Report.requested_by == UUID(payload.id),
    ).with_for_update()).first()
    if not report:
        raise HTTPException(404, "Report not found.")
    authorize_workspace(session, report.workspace_id, payload, "reports:read")
    if report.status not in {"queued", "running"}:
        raise HTTPException(409, "Only queued or running reports can be cancelled.")
    report.status = "cancelled"
    report.completed_at = datetime.now(timezone.utc)
    report.error_message = None
    session.add(report)
    session.commit()
    session.refresh(report)
    return _report_data(report, session)


@router.post("/{report_id}/retry", status_code=202)
async def retry_report(report_id: UUID, session: Session = Depends(get_session), payload: JWTPayload = Depends(get_current_user)):
    previous = _visible_report(session, report_id, payload)
    if previous.status != "failed":
        raise HTTPException(409, "Only failed reports can be retried.")
    workspace = session.get(Workspace, previous.workspace_id)
    if not workspace or workspace.deleted_at:
        raise HTTPException(403, "Workspace access is no longer available.")
    authorize_workspace(session, previous.workspace_id, payload, "reports:create")
    report = Report(
        tenant_id=previous.tenant_id,
        workspace_id=previous.workspace_id,
        requested_by=previous.requested_by,
        format=previous.format,
        start_at=previous.start_at,
        end_at=previous.end_at,
        email_notification=previous.email_notification,
    )
    session.add(report)
    session.flush()
    session.commit()
    session.refresh(report)
    if not await publish_report(ReportBuildEvent(report_id=report.id)):
        report.status = "failed"
        report.error_message = "Could not queue report build. Try again."
        session.add(report)
        session.commit()
        raise HTTPException(503, "Could not queue the report. Please try again.")
    return _report_data(report, session)
