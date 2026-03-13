import math
import smtplib
import os
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv

load_dotenv()

GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")


# ── Haversine Distance Formula ─────────────────────────────────────────────
def haversine(lat1, lon1, lat2, lon2):

    R = 6371

    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


# ── Send Email Alert ────────────────────────────────────────────────────────
def send_alert_email(to_email, issue_type, distance_km, map_link):

    subject = f"⚠ SmartCity Alert: {issue_type} near you!"

    body = f"""
A city issue has been reported near your location.

Issue Type : {issue_type}
Distance   : {distance_km:.1f} km
Map        : {map_link}

Please stay cautious around this area.

SmartCity Alert System
"""

    msg = MIMEMultipart()

    msg["From"] = GMAIL_USER
    msg["To"] = to_email
    msg["Subject"] = subject

    msg.attach(MIMEText(body, "plain"))

    try:

        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()

        server.login(GMAIL_USER, GMAIL_APP_PASSWORD)

        server.send_message(msg)
        server.quit()

        print(f"[EMAIL SENT] {to_email}")

    except Exception as e:
        print(f"[EMAIL ERROR] {e}")