from datetime import datetime, timedelta, timezone
import html
import json
from pathlib import Path
import re
from typing import Optional
import urllib.error
import urllib.parse
import urllib.request
from src.models import Vacancy

_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

_LINKEDIN_HREF_RE = re.compile(r'class="[^"]*base-card__full-link[^"]*"[^>]*href="([^"]+)"', re.IGNORECASE)
_LINKEDIN_ALT_HREF_RE = re.compile(r'href="([^"]+)"[^>]*class="[^"]*base-card__full-link[^"]*"', re.IGNORECASE)
_LINKEDIN_TITLE_RE = re.compile(r'class="[^"]*base-search-card__title[^"]*"[^>]*>(.*?)</h\d>', re.IGNORECASE | re.DOTALL)
_LINKEDIN_COMPANY_RE = re.compile(r'class="[^"]*base-search-card__subtitle[^"]*"[^>]*>(.*?)</h\d>', re.IGNORECASE | re.DOTALL)
_LINKEDIN_LOC_RE = re.compile(r'class="[^"]*job-search-card__location[^"]*"[^>]*>(.*?)</span>', re.IGNORECASE | re.DOTALL)
_LINKEDIN_TIME_RE = re.compile(r'<time[^>]*>(.*?)</time>', re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(raw: str) -> str:
    return " ".join(_TAG_RE.sub(" ", html.unescape(raw)).split())


def _format_age_and_freshness(
    iso_str: Optional[str],
    now: Optional[datetime] = None,
    fresh_hours: int = 3,
) -> tuple[Optional[str], bool]:
    if not iso_str or not isinstance(iso_str, str):
        return None, False
    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        posted_dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None, False

    if posted_dt.tzinfo is None:
        posted_dt = posted_dt.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    delta = ref - posted_dt
    total_seconds = max(0, int(delta.total_seconds()))
    mins = total_seconds // 60
    if mins < 60:
        age_str = f"{mins}m ago"
    elif mins < 24 * 60:
        age_str = f"{mins // 60}h ago"
    else:
        age_str = f"{mins // (24 * 60)}d ago"
    return age_str, delta <= timedelta(hours=fresh_hours)


def parse_linkedin_guest_html(html_text: str) -> list[Vacancy]:
    """Parses LinkedIn public guest search result `<li>` cards."""
    vacancies: list[Vacancy] = []
    if not html_text:
        return vacancies

    for card in re.split(r"<li\b[^>]*>", html_text, flags=re.IGNORECASE)[1:]:
        m_href = _LINKEDIN_HREF_RE.search(card) or _LINKEDIN_ALT_HREF_RE.search(card)
        m_title = _LINKEDIN_TITLE_RE.search(card)
        if not m_href or not m_title:
            continue

        apply_url = html.unescape(m_href.group(1)).strip()
        title = _strip_tags(m_title.group(1))
        m_comp = _LINKEDIN_COMPANY_RE.search(card)
        company = _strip_tags(m_comp.group(1)) if m_comp else "LinkedIn Employer"
        m_loc = _LINKEDIN_LOC_RE.search(card)
        location = _strip_tags(m_loc.group(1)) if m_loc else ""
        m_time = _LINKEDIN_TIME_RE.search(card)
        posted_ago = _strip_tags(m_time.group(1)) if m_time else None

        is_fresh = False
        if posted_ago:
            low = posted_ago.lower()
            is_fresh = any(k in low for k in ("minute", "just now", "second", "1 hour", "2 hours", "3 hours"))

        vacancies.append(
            Vacancy(
                title=title,
                company=company,
                location=location,
                salary_text=None,
                apply_url=apply_url,
                source="linkedin-live",
                posted_ago=posted_ago,
                is_fresh=is_fresh,
                raw_snippet=f"{title} {company} {location}",
            )
        )
    return vacancies


def fetch_linkedin_recent_jobs(
    location: str = "Ahmedabad, Gujarat, India",
    keywords: str = "Flutter OR React OR Node OR Full Stack OR Software Developer OR Web Developer",
    seconds_window: int = 3600,
) -> list[Vacancy]:
    params = urllib.parse.urlencode(
        {
            "keywords": keywords,
            "location": location,
            "f_TPR": f"r{seconds_window}",
            "sortBy": "DD",
        }
    )
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?{params}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
        return parse_linkedin_guest_html(body)
    except Exception as exc:
        print(f"[warn] LinkedIn live feed skipped: {exc}")
        return []


def parse_devglobal_jobs_payload(payload: dict, now: Optional[datetime] = None) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    for item in payload.get("jobs", []) or []:
        title = (item.get("title") or "").strip()
        apply_url = (item.get("url") or "").strip()
        if not title or not apply_url:
            continue
        age_str, is_fresh = _format_age_and_freshness(item.get("postedAt"), now=now)
        excerpt = _strip_tags(item.get("descriptionExcerpt") or "")[:300]
        raw_salary = item.get("salary")
        salary_text = str(raw_salary).strip() if raw_salary and str(raw_salary).lower() != "none" else None
        vacancies.append(
            Vacancy(
                title=title,
                company=(item.get("organization") or "Employer").strip(),
                location=(item.get("location") or "").strip(),
                salary_text=salary_text,
                apply_url=apply_url,
                source="devglobal-live",
                posted_ago=age_str,
                is_fresh=is_fresh,
                raw_snippet=excerpt,
            )
        )
    return vacancies


def fetch_devglobal_jobs() -> list[Vacancy]:
    url = "https://devglobaljobs.com/api/v1/jobs?country=in&limit=100"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        return parse_devglobal_jobs_payload(data)
    except Exception as exc:
        print(f"[warn] DevGlobalJobs live feed skipped: {exc}")
        return []


def parse_smartrecruiters_payload(
    payload: dict, company_slug: str, now: Optional[datetime] = None
) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    for item in payload.get("content", []) or []:
        pid = str(item.get("id") or "").strip()
        title = (item.get("name") or "").strip()
        if not pid or not title:
            continue
        loc_obj = item.get("location") or {}
        loc_parts = [str(loc_obj.get(k) or "").strip() for k in ("city", "region", "country")]
        location = ", ".join(p for p in loc_parts if p)
        company_name = ((item.get("company") or {}).get("name") or company_slug).strip()
        age_str, is_fresh = _format_age_and_freshness(item.get("releasedDate"), now=now)
        apply_url = f"https://jobs.smartrecruiters.com/{company_slug}/{pid}"
        vacancies.append(
            Vacancy(
                title=title,
                company=company_name,
                location=location,
                salary_text=None,
                apply_url=apply_url,
                source="smartrecruiters-ats",
                posted_ago=age_str,
                is_fresh=is_fresh,
                raw_snippet=f"{title} {company_name} {location}",
            )
        )
    return vacancies


def parse_greenhouse_payload(
    payload: dict, company_slug: str, now: Optional[datetime] = None
) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    for item in payload.get("jobs", []) or []:
        title = (item.get("title") or "").strip()
        apply_url = (item.get("absolute_url") or "").strip()
        if not title or not apply_url:
            continue
        location = ((item.get("location") or {}).get("name") or "").strip()
        age_str, is_fresh = _format_age_and_freshness(item.get("updated_at"), now=now)
        vacancies.append(
            Vacancy(
                title=title,
                company=company_slug,
                location=location,
                salary_text=None,
                apply_url=apply_url,
                source="greenhouse-ats",
                posted_ago=age_str,
                is_fresh=is_fresh,
                raw_snippet=_strip_tags(item.get("content") or "")[:300],
            )
        )
    return vacancies


def parse_lever_payload(
    payload: list, company_slug: str, now: Optional[datetime] = None
) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    if not isinstance(payload, list):
        return vacancies
    for item in payload:
        title = (item.get("text") or "").strip()
        apply_url = (item.get("hostedUrl") or "").strip()
        if not title or not apply_url:
            continue
        location = ((item.get("categories") or {}).get("location") or "").strip()
        created_ms = item.get("createdAt")
        iso_str = None
        if isinstance(created_ms, (int, float)):
            iso_str = datetime.fromtimestamp(created_ms / 1000.0, tz=timezone.utc).isoformat()
        age_str, is_fresh = _format_age_and_freshness(iso_str, now=now)
        vacancies.append(
            Vacancy(
                title=title,
                company=company_slug,
                location=location,
                salary_text=None,
                apply_url=apply_url,
                source="lever-ats",
                posted_ago=age_str,
                is_fresh=is_fresh,
                raw_snippet=_strip_tags(item.get("descriptionPlain") or "")[:300],
            )
        )
    return vacancies


def parse_workable_payload(
    payload: dict, company_slug: str, now: Optional[datetime] = None
) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    for item in payload.get("jobs", []) or []:
        title = (item.get("title") or "").strip()
        apply_url = (item.get("url") or item.get("shortlink") or "").strip()
        if not title or not apply_url:
            continue
        loc_parts = [str(item.get(k) or "").strip() for k in ("city", "state", "country")]
        location = ", ".join(p for p in loc_parts if p)
        age_str, is_fresh = _format_age_and_freshness(item.get("published_on"), now=now)
        vacancies.append(
            Vacancy(
                title=title,
                company=company_slug,
                location=location,
                salary_text=None,
                apply_url=apply_url,
                source="workable-ats",
                posted_ago=age_str,
                is_fresh=is_fresh,
                raw_snippet=f"{title} {location}",
            )
        )
    return vacancies


def fetch_ats_boards(config_path: Path) -> list[Vacancy]:
    if not config_path.exists():
        return []
    try:
        entries = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        print(f"[warn] Could not read {config_path}: {exc}")
        return []

    all_vacancies: list[Vacancy] = []
    for entry in entries:
        provider = str(entry.get("provider") or "").lower().strip()
        slug = str(entry.get("slug") or "").strip()
        query = str(entry.get("query") or "").strip()
        if not provider or not slug:
            continue
        try:
            if provider == "smartrecruiters":
                qs = f"?q={urllib.parse.quote(query)}" if query else ""
                url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings{qs}"
                data = json.loads(
                    urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}), timeout=15).read().decode("utf-8", errors="ignore")
                )
                all_vacancies.extend(parse_smartrecruiters_payload(data, company_slug=slug))
            elif provider == "greenhouse":
                url = f"https://api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
                data = json.loads(
                    urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}), timeout=15).read().decode("utf-8", errors="ignore")
                )
                all_vacancies.extend(parse_greenhouse_payload(data, company_slug=slug))
            elif provider == "lever":
                url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
                data = json.loads(
                    urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}), timeout=15).read().decode("utf-8", errors="ignore")
                )
                all_vacancies.extend(parse_lever_payload(data, company_slug=slug))
            elif provider == "workable":
                url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
                data = json.loads(
                    urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}), timeout=15).read().decode("utf-8", errors="ignore")
                )
                all_vacancies.extend(parse_workable_payload(data, company_slug=slug))
        except Exception as exc:
            print(f"[warn] ATS board {provider}/{slug} skipped: {exc}")
    return all_vacancies


def fetch_all_realtime_vacancies(ats_config_path: Optional[Path] = None) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    vacancies.extend(fetch_linkedin_recent_jobs())
    vacancies.extend(fetch_devglobal_jobs())
    if ats_config_path is not None:
        vacancies.extend(fetch_ats_boards(ats_config_path))
    return vacancies
