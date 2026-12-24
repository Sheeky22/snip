import asyncio
from email.message import EmailMessage
import aiosmtplib
from queueing.events import EmailEvent
from queueing.rabbitmq import publish_email


async def send_otp_email(to_email: str, otp: str, exp_time: int, purpose: str = "login"):
    route = "password.reset_requested" if purpose == "password_reset" else "user.otp"
    event = EmailEvent(
        kind="otp",
        to_email=to_email,
        otp=otp,
        expiry_minutes=exp_time,
        purpose=purpose,
        routing_key=route,
        priority=9 if purpose == "password_reset" else 5,
    )
    if not await publish_email(event):
        raise RuntimeError("Could not queue OTP email")


async def deliver_otp_email(to_email: str, otp: str, exp_time: int):

    message = EmailMessage()

    message["From"] = "noreply@snip.local"
    message["To"] = to_email
    message["Subject"] = "Your verification code"

    message.set_content(
        f"""
        Hello,

        Your verification code is: {otp}

        It expires in {exp_time} minutes.

        If you did not request this OTP, ignore this email.
        """
    )

    await aiosmtplib.send(
        message,
        hostname="localhost",
        port=1025,
        start_tls=False
    )


async def send_magic_link_email(to_email: str, link: str, purpose: str, expiry_minutes: int, note: str | None = None):
    route = "user.invited" if purpose == "invite" else "password.reset_requested"
    event = EmailEvent(
        kind="magic_link",
        to_email=to_email,
        link=link,
        purpose=purpose,
        expiry_minutes=expiry_minutes,
        note=note,
        routing_key=route,
        priority=9 if purpose == "admin_password_reset" else 5,
    )
    if not await publish_email(event):
        raise RuntimeError("Could not queue magic link email")


async def deliver_magic_link_email(to_email: str, link: str, purpose: str, expiry_minutes: int, note: str | None = None):
    message = EmailMessage()
    message["From"] = "noreply@snip.local"
    message["To"] = to_email
    message["Subject"] = "You’re invited" if purpose == "invite" else "Password reset"
    intro = "You’ve been invited to join your company workspace." if purpose == "invite" else "An administrator requested a password reset for your account."
    message.set_content(
        f"{intro}\n\n{note + chr(10) + chr(10) if note else ''}Use this single-use link within {expiry_minutes} minutes:\n{link}\n\nIf you did not expect this email, you can ignore it."
    )
    await aiosmtplib.send(message, hostname="localhost", port=1025, start_tls=False)


async def send_report_ready_email(to_email: str, link: str) -> bool:
    event = EmailEvent(
        kind="report_ready",
        to_email=to_email,
        link=link,
        purpose="report",
        expiry_minutes=7 * 24 * 60,
        routing_key="report.ready",
    )
    return await publish_email(event)


async def deliver_report_ready_email(to_email: str, link: str, expiry_minutes: int):
    message = EmailMessage()
    message["From"] = "noreply@snip.local"
    message["To"] = to_email
    message["Subject"] = "Your Snip report is ready"
    message.set_content(
        f"Your requested report is ready. Download it here within {expiry_minutes // 60} hours:\n\n{link}\n"
    )
    await aiosmtplib.send(message, hostname="localhost", port=1025, start_tls=False)


async def deliver_notification_email(to_email: str, subject: str, body: str):
    message = EmailMessage()
    message["From"] = "noreply@snip.local"
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    await aiosmtplib.send(message, hostname="localhost", port=1025, start_tls=False)

# asyncio.run(send_otp_email("test@example.com", "483921",5))
