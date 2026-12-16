from datetime import datetime, timedelta, timezone
from email.header import decode_header
import imaplib
import re
from src.security import sanitize_text


def _decode_mime_header(raw_header: str) -> str:
    parts: list[str] = []
    for chunk, charset in decode_header(raw_header):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="ignore"))
        else:
            parts.append(chunk)
    return " ".join("".join(parts).split())


JOB_ALERT_SENDERS = (
    "glassdoor",
    "linkedin",
    "naukri",
    "indeed",
    "internshala",
    "wellfound",
    "foundit",
    "hirist",
    "instahyre",
)


def fetch_job_emails_from_gmail(
    gmail_user: str,
    app_password: str,
    days: int = 30,
    since_uid: int = 0,
    limit: int = 80,
) -> list[tuple[str, bytes]]:
    """
    Fetches raw RFC822 job-alert emails from Gmail IMAP read-only (BODY.PEEK[]).
    Supports both older email backfill (`days`) and incremental new-mail polling (`since_uid`).
    """
    results: list[tuple[str, bytes]] = []
    mail = None
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        mail.login(gmail_user, app_password)
        mail.select('"[Gmail]/All Mail"', readonly=True)

        if since_uid > 0:
            status, data = mail.uid("SEARCH", None, f"UID {since_uid + 1}:*")
        else:
            since_date = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%d-%b-%Y")
            status, data = mail.uid("SEARCH", None, f"SINCE {since_date}")

        if status != "OK" or not data or not data[0]:
            return results

        uids = data[0].decode("ascii").split()
        # Filter if using since_uid because IMAP UID X:* always includes max UID if X > max
        if since_uid > 0:
            uids = [u for u in uids if u.isdigit() and int(u) > since_uid]

        # Inspect headers first so we only pull bodies of job-related emails quickly
        uids = uids[-400:]  # cap window for speed
        candidate_uids: list[str] = []
        if uids:
            uid_range = ",".join(uids)
            h_status, h_data = mail.uid(
                "FETCH",
                uid_range,
                "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])",
            )
            if h_status == "OK":
                for item in h_data:
                    if not isinstance(item, tuple):
                        continue
                    meta = item[0].decode("utf-8", errors="ignore")
                    raw_hdr = item[1].decode("utf-8", errors="ignore")
                    header_txt = _decode_mime_header(raw_hdr).lower()
                    uid_val = ""
                    m_uid = re.search(r"UID\s+(\d+)", meta)
                    if m_uid:
                        uid_val = m_uid.group(1)
                    else:
                        for token in meta.split():
                            if token.isdigit():
                                uid_val = token
                    is_job_sender = any(s in header_txt for s in JOB_ALERT_SENDERS)
                    is_job_subject = any(
                        kw in header_txt
                        for kw in ("job alert", "new jobs", "recommended jobs", "vacancy", "opening", "hiring")
                    )
                    if uid_val and (is_job_sender or is_job_subject):
                        candidate_uids.append(uid_val)

        for uid in candidate_uids[-limit:]:
            f_status, f_data = mail.uid("FETCH", uid, "(BODY.PEEK[])")
            if f_status == "OK" and f_data:
                for item in f_data:
                    if isinstance(item, tuple):
                        results.append((uid, item[1]))
                        break
        return results
    except Exception as exc:
        raise RuntimeError(
            sanitize_text(f"Gmail IMAP fetch failed: {exc}", (gmail_user, app_password))
        ) from None
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass
