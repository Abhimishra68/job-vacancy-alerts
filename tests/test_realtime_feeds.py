from datetime import datetime, timedelta, timezone
from pathlib import Path
from src.models import Vacancy
from src.realtime_feeds import (
    parse_devglobal_jobs_payload,
    parse_linkedin_guest_html,
    parse_smartrecruiters_payload,
)
from src.runner import process_vacancies
from src.state_store import StateStore, canonical_vacancy_key
from src.telegram_notifier import format_telegram_message


def test_parses_linkedin_guest_recent_html_cards_with_freshness():
    sample_html = """
    <li>
      <div class="base-card base-search-card">
        <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/flutter-developer-at-fintech-4123456789?position=1&amp;trackingId=xyz">
          <span class="sr-only">Flutter Developer</span>
        </a>
        <div class="base-search-card__info">
          <h3 class="base-search-card__title">Flutter Developer</h3>
          <h4 class="base-search-card__subtitle"><a>Ahmedabad FinTech</a></h4>
          <div class="base-search-card__metadata">
            <span class="job-search-card__location">Ahmedabad, Gujarat, India</span>
            <time class="job-search-card__listdate--new" datetime="2026-12-15">12 minutes ago</time>
          </div>
        </div>
      </div>
    </li>
    """
    vacancies = parse_linkedin_guest_html(sample_html)
    assert len(vacancies) == 1
    v = vacancies[0]
    assert v.title == "Flutter Developer"
    assert v.company == "Ahmedabad FinTech"
    assert "Ahmedabad" in v.location
    assert v.source == "linkedin-live"
    assert v.posted_ago == "12 minutes ago"
    assert v.is_fresh is True
    assert "4123456789" in v.apply_url


def test_parses_devglobal_jobs_json_and_computes_freshness():
    now = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
    recent_iso = (now - timedelta(minutes=15)).isoformat().replace("+00:00", "Z")
    old_iso = (now - timedelta(days=3)).isoformat().replace("+00:00", "Z")

    payload = {
        "jobs": [
            {
                "id": "190132999",
                "title": "Full Stack React Node Developer",
                "organization": "GIFT FinTech",
                "location": "Gandhinagar, Gujarat, India",
                "salary": "4.5 LPA",
                "descriptionExcerpt": "React, Node.js, PostgreSQL, 0-2 years",
                "postedAt": recent_iso,
                "url": "https://devglobaljobs.com/jobs/detail/190132999",
            },
            {
                "id": "190132111",
                "title": "Flutter Developer",
                "organization": "Old Co",
                "location": "Ahmedabad, India",
                "salary": "₹18,000/month",
                "descriptionExcerpt": "Flutter",
                "postedAt": old_iso,
                "url": "https://devglobaljobs.com/jobs/detail/190132111",
            },
        ]
    }
    vacancies = parse_devglobal_jobs_payload(payload, now=now)
    assert len(vacancies) == 2
    assert vacancies[0].is_fresh is True
    assert vacancies[0].posted_ago == "15m ago"
    assert vacancies[0].salary_text == "4.5 LPA"
    assert vacancies[1].is_fresh is False


def test_parses_smartrecruiters_ats_postings():
    now = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
    recent_iso = (now - timedelta(minutes=25)).isoformat().replace("+00:00", "Z")
    payload = {
        "content": [
            {
                "id": "744000012345",
                "name": "Software Developer (React / TypeScript)",
                "company": {"name": "GlobalTech"},
                "location": {"city": "Ahmedabad", "region": "GJ", "country": "in"},
                "releasedDate": recent_iso,
                "ref": "https://api.smartrecruiters.com/v1/companies/GlobalTech/postings/744000012345",
            }
        ]
    }
    vacancies = parse_smartrecruiters_payload(payload, company_slug="GlobalTech", now=now)
    assert len(vacancies) == 1
    assert vacancies[0].title == "Software Developer (React / TypeScript)"
    assert "Ahmedabad" in vacancies[0].location
    assert vacancies[0].is_fresh is True
    assert "jobs.smartrecruiters.com/GlobalTech/744000012345" in vacancies[0].apply_url


def test_cross_source_linkedin_dedup_and_first_mover_telegram_badge(tmp_path: Path):
    live_v = Vacancy(
        title="React Developer",
        company="GIFT Corp",
        location="Ahmedabad, Gujarat",
        salary_text="4 LPA",
        apply_url="https://in.linkedin.com/jobs/view/react-developer-at-gift-corp-4123456789?position=1",
        source="linkedin-live",
        posted_ago="8 minutes ago",
        is_fresh=True,
    )
    email_v = Vacancy(
        title="React Developer",
        company="GIFT Corp",
        location="Ahmedabad, Gujarat",
        salary_text=None,
        apply_url="https://www.linkedin.com/comm/jobs/view/4123456789/?trackingId=abc",
        source="linkedin",
    )
    assert canonical_vacancy_key(live_v) == canonical_vacancy_key(email_v)

    msg = format_telegram_message(live_v)
    assert "FIRST-MOVER" in msg
    assert "8 minutes ago" in msg

    low_pay_live = Vacancy(
        title="React Developer",
        company="LowPay",
        location="Ahmedabad",
        salary_text="₹15,000 a month",
        apply_url="https://in.linkedin.com/jobs/view/9999999999",
        source="linkedin-live",
        posted_ago="5 minutes ago",
        is_fresh=True,
    )
    store = StateStore(tmp_path / "seen.json")
    sent: list[Vacancy] = []
    summary = process_vacancies([low_pay_live, live_v, email_v], store, notify_fn=lambda v: sent.append(v) or True)
    assert summary["matched_sent"] == 1
    assert summary["skipped_duplicate"] == 1
    assert summary["rejected_count"] == 1
    assert sent[0].source == "linkedin-live"
