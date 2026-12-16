import argparse
import os
from pathlib import Path
import time
from typing import Callable, Iterable
from src.config import CandidateProfile, load_profile_from_env
from src.email_parser import parse_job_alert_email
from src.imap_fetcher import fetch_job_emails_from_gmail
from src.matcher import evaluate_vacancy
from src.models import Vacancy
from src.realtime_feeds import fetch_all_realtime_vacancies
from src.security import sanitize_text
from src.state_store import StateStore
from src.telegram_notifier import format_telegram_message, send_telegram_message


def load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#") or "=" not in clean:
            continue
        k, v = clean.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ and v:
            os.environ[k] = v


def process_vacancies(
    vacancies: Iterable[Vacancy],
    state_store: StateStore,
    profile: CandidateProfile | None = None,
    notify_fn: Callable[[Vacancy], bool] | None = None,
) -> dict:
    prof = profile or load_profile_from_env()
    ordered = sorted(vacancies, key=lambda v: 0 if v.is_fresh else 1)
    matched_vacancies: list[Vacancy] = []
    rejected: list[tuple[Vacancy, str]] = []
    matched_sent = 0
    skipped_duplicate = 0
    total_parsed = len(ordered)

    try:
        for v in ordered:
            decision = evaluate_vacancy(v, prof)
            if not decision.matched:
                rejected.append((v, decision.reject_reason or "Did not match"))
                continue
            if state_store.is_seen(v):
                skipped_duplicate += 1
                continue
            ok = True if notify_fn is None else notify_fn(v)
            if ok:
                state_store.mark_seen(v)
                matched_sent += 1
                matched_vacancies.append(v)
    finally:
        state_store.save()
    return {
        "total_parsed": total_parsed,
        "matched_sent": matched_sent,
        "skipped_duplicate": skipped_duplicate,
        "rejected_count": len(rejected),
        "matched_vacancies": matched_vacancies,
        "rejected": rejected,
    }


def process_raw_emails(
    raw_emails: Iterable[tuple[str, bytes]],
    state_store: StateStore,
    profile: CandidateProfile | None = None,
    notify_fn: Callable[[Vacancy], bool] | None = None,
) -> dict:
    parsed_all: list[Vacancy] = []
    uids: list[str] = []
    for uid, raw_bytes in raw_emails:
        parsed_all.extend(parse_job_alert_email(raw_bytes, uid=uid))
        uids.append(uid)

    summary = process_vacancies(parsed_all, state_store, profile=profile, notify_fn=notify_fn)
    for uid in uids:
        state_store.advance_uid(uid)
    state_store.save()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="24/7 First-Mover Job Vacancy -> Telegram Notifier")
    parser.add_argument("--days", type=int, default=int(os.getenv("LOOKBACK_DAYS", "30")))
    parser.add_argument("--use-since-uid", action="store_true", help="Only fetch emails newer than last_uid")
    parser.add_argument("--realtime", action="store_true", help="Poll real-time LinkedIn/DevGlobal/ATS feeds first")
    parser.add_argument("--skip-gmail", action="store_true", help="Skip Gmail IMAP polling")
    parser.add_argument("--dry-run", action="store_true", help="Print matches instead of calling Telegram API")
    parser.add_argument("--state-file", default="state/seen_jobs.json")
    parser.add_argument("--env-file", default="")
    args = parser.parse_args()

    if args.env_file:
        load_dotenv_file(Path(args.env_file))
    else:
        load_dotenv_file(Path(".env"))
        fallback_env = os.getenv("FALLBACK_ENV_FILE", "").strip()
        if fallback_env:
            load_dotenv_file(Path(fallback_env))

    store = StateStore(Path(args.state_file))
    use_realtime = args.realtime or os.getenv("ENABLE_REALTIME_FEEDS", "false").lower() == "true"
    in_ci = os.getenv("CI", "").lower() == "true"

    def _notify(v: Vacancy) -> bool:
        if args.dry_run or not os.getenv("TELEGRAM_BOT_TOKEN"):
            if in_ci:
                print(f"[CI dry-run] Matched role in {v.location or 'target'} ({v.source})")
            else:
                print("---")
                print(format_telegram_message(v))
            return True
        ok = send_telegram_message(v)
        if ok:
            time.sleep(0.35)
        return ok

    realtime_vacancies: list[Vacancy] = []
    if use_realtime:
        ats_path = Path(os.getenv("ATS_CONFIG_PATH", "ats_boards.json"))
        realtime_vacancies = fetch_all_realtime_vacancies(ats_config_path=ats_path)

    raw_emails: list[tuple[str, bytes]] = []
    if not args.skip_gmail:
        gmail_user = os.getenv("GMAIL_USER", "").lstrip("\ufeff").strip()
        gmail_pw = os.getenv("GMAIL_APP_PASSWORD", "").lstrip("\ufeff").strip()
        if not gmail_user or not gmail_pw:
            raise SystemExit("GMAIL_USER and GMAIL_APP_PASSWORD are required")
        since_uid = store.last_uid if args.use_since_uid else 0
        raw_emails = fetch_job_emails_from_gmail(
            gmail_user=gmail_user,
            app_password=gmail_pw,
            days=args.days,
            since_uid=since_uid,
        )

    all_vacancies = list(realtime_vacancies)
    for uid, raw_bytes in raw_emails:
        all_vacancies.extend(parse_job_alert_email(raw_bytes, uid=uid))

    try:
        summary = process_vacancies(all_vacancies, store, notify_fn=_notify)
    except Exception as exc:
        secrets_tuple = (
            os.getenv("GMAIL_USER", ""),
            os.getenv("GMAIL_APP_PASSWORD", ""),
            os.getenv("TELEGRAM_BOT_TOKEN", ""),
            os.getenv("TELEGRAM_CHAT_ID", ""),
        )
        raise SystemExit(sanitize_text(f"Runner error: {exc}", secrets_tuple)) from None

    for uid, _ in raw_emails:
        store.advance_uid(uid)
    store.save()

    reasons_counts: dict[str, int] = {}
    for _, reason in summary["rejected"]:
        low_r = reason.lower()
        if "location" in low_r or "non-india" in low_r:
            bucket = "location"
        elif "excluded title" in low_r:
            bucket = "excluded_title"
        elif "experience" in low_r:
            bucket = "experience"
        elif "salary" in low_r:
            bucket = "salary"
        else:
            bucket = "role"
        reasons_counts[bucket] = reasons_counts.get(bucket, 0) + 1
    breakdown = ", ".join(f"{k}={v}" for k, v in sorted(reasons_counts.items())) or "none"

    print(
        f"Realtime cards: {len(realtime_vacancies)} | Emails scanned: {len(raw_emails)} | "
        f"Total cards parsed: {summary['total_parsed']} | Matched & sent: {summary['matched_sent']} | "
        f"Duplicates skipped: {summary['skipped_duplicate']} | "
        f"Rejected: {summary['rejected_count']} ({breakdown}) | last_uid={store.last_uid}"
    )


if __name__ == "__main__":
    main()
