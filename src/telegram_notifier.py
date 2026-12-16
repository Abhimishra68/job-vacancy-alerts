import html
import json
import os
import time
import urllib.error
import urllib.request
from src.models import Vacancy
from src.security import sanitize_text


def format_telegram_message(v: Vacancy) -> str:
    salary_display = html.escape(v.salary_text) if v.salary_text else "Not disclosed (≥ ₹25k budget check passed)"
    loc_display = html.escape(v.location or "Ahmedabad / Gandhinagar")
    if v.is_fresh:
        age_text = html.escape(v.posted_ago or "just now")
        header = f"<b>⚡ FIRST-MOVER ALERT ({html.escape(v.source.title())}) — Posted {age_text}</b>"
    else:
        header = f"<b>New Job Match ({html.escape(v.source.title())})</b>"
    posted_line = f"\n<b>Posted:</b> {html.escape(v.posted_ago)}" if v.posted_ago and not v.is_fresh else ""
    return (
        f"{header}\n"
        f"<b>Role:</b> {html.escape(v.title)}\n"
        f"<b>Company:</b> {html.escape(v.company)}\n"
        f"<b>Location:</b> {loc_display}"
        f"{posted_line}\n"
        f"<b>Salary:</b> {salary_display}\n"
        f"<b>Apply:</b> {html.escape(v.apply_url)}"
    )


def send_telegram_message(
    v: Vacancy,
    bot_token: str | None = None,
    chat_id: str | None = None,
    max_attempts: int = 3,
    base_delay_sec: float = 0.5,
) -> bool:
    token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    cid = chat_id or os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not cid:
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set to send alerts")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": cid,
            "text": format_telegram_message(v),
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
    ).encode("utf-8")

    last_exc: Exception | None = None
    attempts = max(1, max_attempts)
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "Connection": "close"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return 200 <= resp.status < 300
        except urllib.error.HTTPError as exc:
            last_exc = exc
            # Do not retry permanent 4xx client errors other than 429 rate-limit
            if exc.code != 429 and 400 <= exc.code < 500:
                break
            if attempt < attempts:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = float(retry_after) if retry_after and retry_after.isdigit() else base_delay_sec * (2 ** (attempt - 1))
                time.sleep(min(delay, 10.0))
        except Exception as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(min(base_delay_sec * (2 ** (attempt - 1)), 5.0))

    raise RuntimeError(
        sanitize_text(f"Telegram delivery failed: {last_exc}", (token, cid))
    ) from None
