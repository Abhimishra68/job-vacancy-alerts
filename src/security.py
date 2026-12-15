import re
from typing import Iterable

_TELEGRAM_BOT_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def sanitize_text(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Removes secrets, Telegram bot tokens, and email addresses from error/log strings."""
    cleaned = text
    for secret in extra_secrets:
        if secret and len(secret.strip()) >= 3:
            cleaned = cleaned.replace(secret.strip(), "<REDACTED>")
    cleaned = _TELEGRAM_BOT_RE.sub("bot<REDACTED>", cleaned)
    cleaned = _EMAIL_RE.sub("<REDACTED_EMAIL>", cleaned)
    return cleaned
