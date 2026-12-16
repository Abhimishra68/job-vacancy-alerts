from email.message import EmailMessage
from pathlib import Path
from src.runner import process_raw_emails
from src.state_store import StateStore
from src.telegram_notifier import format_telegram_message
from src.models import Vacancy


def _make_alert(subject: str, sender: str, html: str) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = "candidate@example.com"
    msg.set_content("HTML email")
    msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


def test_formats_telegram_message_with_salary_and_apply_link():
    v = Vacancy(
        title="Flutter Developer",
        company="FinTech Gujarat",
        location="Ahmedabad, Gujarat",
        salary_text="₹30,000 - ₹45,000 a month",
        apply_url="https://www.glassdoor.co.in/job-listing/999",
        source="glassdoor",
    )
    msg = format_telegram_message(v)
    assert "Flutter Developer" in msg
    assert "FinTech Gujarat" in msg
    assert "Ahmedabad" in msg
    assert "30,000" in msg
    assert "https://www.glassdoor.co.in/job-listing/999" in msg


def test_process_raw_emails_filters_low_salary_and_deduplicates_older_then_new_mails(tmp_path: Path):
    state_file = tmp_path / "seen_jobs.json"
    store = StateStore(state_file)
    sent: list[Vacancy] = []

    older_email = _make_alert(
        "Glassdoor Alert: 2 jobs in Ahmedabad",
        "Glassdoor <noreply@glassdoor.com>",
        """
        <html><body>
          <p><a href="https://www.glassdoor.co.in/job-listing/101">Flutter Developer</a>
          FinTech Labs · Ahmedabad · ₹32,000 a month</p>
          <p><a href="https://www.glassdoor.co.in/job-listing/102">React Developer</a>
          LowPay Co · Ahmedabad · ₹18,000 a month</p>
        </body></html>
        """,
    )

    # First run on older emails: only 101 (>= 25k/mo) matches, 102 (< 25k/mo) rejected
    summary1 = process_raw_emails(
        raw_emails=[("500", older_email)],
        state_store=store,
        notify_fn=lambda v: sent.append(v) or True,
    )
    assert summary1["matched_sent"] == 1
    assert summary1["rejected_count"] == 1
    assert len(sent) == 1
    assert sent[0].title == "Flutter Developer"
    assert store.last_uid == 500

    # Re-running same older email skips duplicates cleanly
    summary2 = process_raw_emails(
        raw_emails=[("500", older_email)],
        state_store=store,
        notify_fn=lambda v: sent.append(v) or True,
    )
    assert summary2["matched_sent"] == 0
    assert summary2["skipped_duplicate"] == 1

    # New email arrives with higher UID (505) and valid GIFT City Full Stack job
    new_email = _make_alert(
        "New LinkedIn Job Alert",
        "LinkedIn <jobalerts-noreply@linkedin.com>",
        """
        <html><body>
          <p><a href="https://www.linkedin.com/jobs/view/77777">Full Stack Node.js Developer</a>
          GIFT Tech · GIFT City, Gandhinagar · 4.0 LPA</p>
        </body></html>
        """,
    )
    summary3 = process_raw_emails(
        raw_emails=[("505", new_email)],
        state_store=store,
        notify_fn=lambda v: sent.append(v) or True,
    )
    assert summary3["matched_sent"] == 1
    assert store.last_uid == 505
    assert len(sent) == 2


def test_deduplicates_glassdoor_same_job_listing_id_with_different_tracking_params(tmp_path: Path):
    from src.state_store import canonical_vacancy_key

    v1 = Vacancy(
        title="WidleJavaScript DeveloperAhmedabad",
        company="Widle",
        location="Ahmedabad",
        salary_text="₹2L - ₹5L",
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?guid=AAA111&cb=100&jobListingId=1010351701036",
        source="glassdoor",
    )
    v2 = Vacancy(
        title="WidleJavaScript DeveloperAhmedabad",
        company="Widle",
        location="Ahmedabad",
        salary_text="₹2L - ₹5L",
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?guid=BBB222&cb=999&jobListingId=1010351701036",
        source="glassdoor",
    )
    assert canonical_vacancy_key(v1) == canonical_vacancy_key(v2)


def test_send_telegram_message_retries_transient_connection_reset(monkeypatch):
    import urllib.error
    from src.telegram_notifier import send_telegram_message

    calls = {"count": 0}

    class FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    def flaky_urlopen(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] < 3:
            raise urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", flaky_urlopen)
    v = Vacancy(
        title="Full Stack Developer",
        company="SalesUP",
        location="Remote",
        salary_text="₹30K - ₹40K",
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?jobListingId=900111",
        source="glassdoor",
    )
    assert send_telegram_message(v, bot_token="12345:FAKE", chat_id="111", max_attempts=3, base_delay_sec=0.01) is True
    assert calls["count"] == 3

