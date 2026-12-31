"""Alert email. Never raises: a mail problem must not stop an analysis."""
import logging, os, smtplib
from email.message import EmailMessage

log = logging.getLogger(__name__)

def send_mail(to, text, image=None):
    if not os.getenv("SMTP_HOST"):
        return "not configured"
    missing = [k for k in ("SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM") if not os.getenv(k)]
    if missing:
        log.warning("Email not sent, missing settings: %s", ", ".join(missing))
        return "not configured: settings missing"
    try:
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = "VISION360 AI - Construction Safety Alert", os.environ["SMTP_FROM"], to
        m.set_content(text + "\n\nAI detection. Please review the evidence before taking action.")
        if image:
            m.add_attachment(image, maintype="image", subtype="jpeg", filename="evidence.jpg")
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587), timeout=15) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(m)
        return "accepted by mail server"
    except Exception:
        log.exception("Email failed")
        return "failed"

BREVO_URL = "https://api.brevo.com/v3/smtp/email"

def send_brevo(to, subject, text, image=None):
    """Brevo transactional email over HTTPS. The status only says what Brevo answered; delivery is NOT confirmed."""
    import base64, json, urllib.error, urllib.request
    key, sender = os.getenv("BREVO_API_KEY"), os.getenv("MAIL_FROM_EMAIL")
    if not key or not sender:
        return "not configured: MAIL_FROM_EMAIL missing" if key else "not configured"
    body = {"sender": {"email": sender, "name": os.getenv("MAIL_FROM_NAME", "VISION360 AI")}, "to": [{"email": to}], "subject": subject, "textContent": text}
    if image: body["attachment"] = [{"name": "evidence.jpg", "content": base64.b64encode(image).decode()}]
    request = urllib.request.Request(BREVO_URL, json.dumps(body).encode(), {"api-key": key, "content-type": "application/json", "accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return "accepted by Brevo (delivery not confirmed)" if response.status in (200, 201, 202) else f"failed: HTTP {response.status}"
    except urllib.error.HTTPError as error:
        log.warning("Brevo rejected the email: HTTP %s", error.code); return f"failed: HTTP {error.code}"
    except Exception:
        log.warning("Brevo request failed"); return "failed: no response from Brevo"

def send_alert(to, subject, text, image=None):
    """Brevo when BREVO_API_KEY is set, otherwise SMTP when SMTP_HOST is set, otherwise 'not configured'."""
    if os.getenv("BREVO_API_KEY"): return send_brevo(to, subject, text, image)
    return send_mail(to, text, image)
