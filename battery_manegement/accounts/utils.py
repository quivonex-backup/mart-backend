import random
from django.core.mail import EmailMultiAlternatives
from django.conf import settings


def generate_otp():
    return str(random.randint(100000, 999999))


def send_otp_email(email, otp):

    subject = "Your QNX Mart B2B Verification Code"

    text_content = f"""
Hello,

Your QNX Mart B2B verification code is {otp}.

This code is valid for 10 minutes.

If you did not request this code, please ignore this email.

Regards,
QNX Mart B2B Team
"""

    html_content = f"""
    <html>
    <body style="font-family:Arial,sans-serif;background:#f5f7fa;padding:20px;">
        <div style="max-width:500px;margin:auto;background:white;padding:25px;border-radius:8px;">

            <h2 style="text-align:center;color:#303f9f;">
                QNX Mart B2B
            </h2>

            <p>Hello,</p>

            <p>Your verification code is:</p>

            <h1 style="text-align:center;letter-spacing:8px;">
                {otp}
            </h1>

            <p>This code is valid for <b>10 minutes</b>.</p>

            <p>If you did not request this code, please ignore this email.</p>

            <p>Regards,<br>
            <b>QNX Mart B2B Team</b></p>

        </div>
    </body>
    </html>
    """

    message = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
        headers={
            "Reply-To": settings.EMAIL_HOST_USER,
            "X-Mailer": "QNX Mart B2B"
        }
    )

    message.attach_alternative(html_content, "text/html")

    return message.send(fail_silently=False)