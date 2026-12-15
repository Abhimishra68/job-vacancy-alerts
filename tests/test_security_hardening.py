import json
from pathlib import Path
import re
import urllib.error
import pytest
from src.imap_fetcher import fetch_job_emails_from_gmail
from src.models import Vacancy
from src.security import sanitize_text
from src.telegram_notifier import send_telegram_message

ROOT = Path(__file__).resolve().parent.parent


def test_sanitize_text_strips_telegram_tokens_emails_and_explicit_secrets():
    fake_tok = "12345678:" + "XYZ_SecretToken_987654"
    raw = (
        f"Failed calling https://api.telegram.org/bot{fake_tok}/sendMessage "
        "for user secret_user@gmail.com with app_pw=abcd_efgh_ijkl_mnop and chat=99887766"
    )
    cleaned = sanitize_text(raw, extra_secrets=("abcd_efgh_ijkl_mnop", "99887766"))
    assert "12345678" not in cleaned
    assert "XYZ_SecretToken_987654" not in cleaned
    assert "secret_user@gmail.com" not in cleaned
    assert "abcd_efgh_ijkl_mnop" not in cleaned
    assert "99887766" not in cleaned
    assert "bot<REDACTED>" in cleaned
    assert "<REDACTED_EMAIL>" in cleaned
    assert "<REDACTED>" in cleaned


def test_send_telegram_message_never_leaks_bot_token_or_chat_id_on_error(monkeypatch):
    fake_tok = "12345678:" + "SECRET_BOT_KEY_XYZ_01"

    def fake_urlopen(*args, **kwargs):
        raise urllib.error.URLError(f"Failed https://api.telegram.org/bot{fake_tok}/sendMessage")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    v = Vacancy(
        title="Flutter Developer",
        company="Acme",
        location="Ahmedabad",
        salary_text="3.6 LPA",
        apply_url="https://example.com/job/1",
        source="glassdoor",
    )
    with pytest.raises(RuntimeError) as exc_info:
        send_telegram_message(v, bot_token=fake_tok, chat_id="987654321")

    msg = str(exc_info.value)
    assert "SECRET_BOT_KEY_XYZ" not in msg
    assert "12345678" not in msg
    assert "987654321" not in msg
    assert exc_info.value.__cause__ is None


def test_fetch_gmail_never_leaks_email_or_app_password_on_error(monkeypatch):
    class FakeImap:
        def __init__(self, *args, **kwargs):
            pass

        def login(self, user, password):
            raise RuntimeError(f"IMAP LOGIN failed for user={user} password={password}")

        def logout(self):
            pass

    monkeypatch.setattr("imaplib.IMAP4_SSL", FakeImap)
    with pytest.raises(RuntimeError) as exc_info:
        fetch_job_emails_from_gmail("victim_user@gmail.com", "supersecretapppw", days=1)

    msg = str(exc_info.value)
    assert "victim_user@gmail.com" not in msg
    assert "supersecretapppw" not in msg
    assert exc_info.value.__cause__ is None


def test_github_workflow_follows_strict_public_repo_security_rules():
    wf = (ROOT / ".github" / "workflows" / "vacancy-watch.yml").read_text(encoding="utf-8")
    assert "pull_request" not in wf
    assert "github.event.inputs" in wf
    # Ensure no direct interpolation of workflow_dispatch input inside shell run scripts
    for line in wf.splitlines():
        if "python -m" in line:
            assert "github.event.inputs" not in line
    assert "github.repository == 'Abhimishra68/job-vacancy-alerts'" in wf
    assert "timeout-minutes:" in wf
    assert "concurrency:" in wf

    uses_lines = re.findall(r"uses:\s*([^\s#]+)", wf)
    assert len(uses_lines) >= 2
    for ref in uses_lines:
        assert re.search(r"@[0-9a-f]{40}$", ref), f"Action not pinned to 40-char SHA: {ref}"


def test_tracked_source_and_state_files_contain_no_pii_local_paths_or_secrets():
    personal_email = "abhishekmishra08195" + "@gmail.com"
    win_dl_path = "D:" + "\\Downloads"
    win_home_path = "C:" + "\\Users\\abhis"
    token_re = re.compile(r"\d{8,}:[A-Za-z0-9_-]{20,}")

    for sub in ("src", "tests", ".github"):
        for fp in (ROOT / sub).rglob("*"):
            if not fp.is_file() or "__pycache__" in fp.parts:
                continue
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            assert personal_email not in txt, f"Personal email found in {fp}"
            assert win_dl_path not in txt, f"Local Downloads path found in {fp}"
            assert win_home_path not in txt, f"Local user home path found in {fp}"
            assert not token_re.search(txt), f"Bot token pattern found in {fp}"

    for fname in ("README.md", "ats_boards.json"):
        txt = (ROOT / fname).read_text(encoding="utf-8", errors="ignore")
        assert personal_email not in txt
        assert win_dl_path not in txt
        assert win_home_path not in txt

    state_file = ROOT / "state" / "seen_jobs.json"
    if state_file.exists():
        data = json.loads(state_file.read_text(encoding="utf-8-sig"))
        assert isinstance(data.get("last_uid"), int)
        for key in data.get("seen_keys", []):
            assert re.fullmatch(r"[0-9a-f]{24}", key), f"Non-hash key in state file: {key}"
