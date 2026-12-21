import asyncio
from email.message import EmailMessage
import aiosmtplib


async def send_otp_email(to_email: str, otp: str,exp_time:int):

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
    message = EmailMessage()
    message["From"] = "noreply@snip.local"
    message["To"] = to_email
    message["Subject"] = "You’re invited" if purpose == "invite" else "Password reset"
    intro = "You’ve been invited to join your company workspace." if purpose == "invite" else "An administrator requested a password reset for your account."
    message.set_content(
        f"{intro}\n\n{note + chr(10) + chr(10) if note else ''}Use this single-use link within {expiry_minutes} minutes:\n{link}\n\nIf you did not expect this email, you can ignore it."
    )
    await aiosmtplib.send(message, hostname="localhost", port=1025, start_tls=False)

# asyncio.run(send_otp_email("test@example.com", "483921",5))
