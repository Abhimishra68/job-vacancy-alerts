from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
import re
from typing import Optional
from src.models import Vacancy
from src.salary_parser import parse_monthly_salary_inr

_IGNORE_URL_TERMS = (
    "unsubscribe",
    "privacy",
    "help",
    "settings",
    "preferences",
    "manage-alerts",
    "optout",
    "terms",
    "support",
    "linkedin.com/e/v2",
    "facebook.com",
    "twitter.com",
    "instagram.com",
)

_JOB_URL_HINTS = (
    "job",
    "jobs",
    "career",
    "vacancy",
    "apply",
    "posting",
    "listing",
    "naukri.com",
    "glassdoor",
    "linkedin.com/comm/jobs",
    "linkedin.com/jobs",
    "indeed.com",
    "internshala",
    "wellfound",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
)

_IGNORE_LINK_TEXTS = {
    "view job",
    "apply now",
    "apply",
    "see all jobs",
    "view all jobs",
    "unsubscribe",
    "learn more",
    "manage alerts",
    "view in browser",
}

_LOC_HINT = re.compile(
    r"(ahmedabad|gandhinagar|gift\s*city|gujarat|bengaluru|bangalore|pune|mumbai|delhi|hyderabad|remote|india)",
    re.IGNORECASE,
)


class _CardExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[dict] = []
        self._in_a = False
        self._cur_href: str = ""
        self._cur_a_text: list[str] = []
        self._text_chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if t == "a":
            href = dict(attrs).get("href") or ""
            self._in_a = True
            self._cur_href = href.strip()
            self._cur_a_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "a" and self._in_a:
            link_text = " ".join("".join(self._cur_a_text).split())
            self.blocks.append(
                {
                    "type": "link",
                    "href": self._cur_href,
                    "text": link_text,
                    "chunk_idx": len(self._text_chunks),
                }
            )
            if link_text:
                self._text_chunks.append(link_text)
            self._in_a = False
            self._cur_href = ""
            self._cur_a_text = []
        elif t in ("tr", "div", "p", "li", "td", "br"):
            self._text_chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_a:
            self._cur_a_text.append(data)
        else:
            cleaned = " ".join(data.split())
            if cleaned:
                self._text_chunks.append(cleaned)


def _detect_source(sender: str, subject: str, body: str) -> str:
    hay = f"{sender} {subject} {body[:500]}".lower()
    for name in ("glassdoor", "linkedin", "naukri", "indeed", "internshala", "wellfound"):
        if name in hay:
            return name
    return "email"


def _is_job_link(href: str, text: str) -> bool:
    if not href or not href.startswith("http"):
        return False
    href_l = href.lower()
    text_l = text.lower().strip()
    if not text_l or len(text_l) < 4 or text_l in _IGNORE_LINK_TEXTS:
        return False
    if any(bad in href_l for bad in _IGNORE_URL_TERMS):
        return False
    return any(hint in href_l for hint in _JOB_URL_HINTS)


def _extract_location(context: str) -> str:
    m = _LOC_HINT.search(context)
    if not m:
        return ""
    start = max(0, m.start() - 18)
    end = min(len(context), m.end() + 20)
    snippet = context[start:end].strip(" ·-|\n\t,")
    # Try returning from the matched city forward if clean
    for part in re.split(r"[·|\n]", context):
        if _LOC_HINT.search(part):
            return " ".join(part.split())[:80]
    return " ".join(snippet.split())[:80]


def _extract_company(context: str, title: str, location: str) -> str:
    cleaned = context.replace(title, "", 1)
    if location:
        cleaned = cleaned.replace(location, "")
    parts = [p.strip(" ·-\n\t") for p in re.split(r"[·|\n]|(?:\s+-\s+)", cleaned)]
    for p in parts:
        if p and len(p) >= 2 and not parse_monthly_salary_inr(p):
            return p[:80]
    return "Unknown Company"


def parse_job_alert_email(raw_bytes: bytes, uid: str = "") -> list[Vacancy]:
    """Parses a raw MIME job-alert email into normalized Vacancy records."""
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    subject = str(msg.get("Subject", ""))
    sender = str(msg.get("From", ""))

    html_part = ""
    text_part = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/html" and not html_part:
                html_part = part.get_content()
            elif ctype == "text/plain" and not text_part:
                text_part = part.get_content()
    else:
        ctype = msg.get_content_type()
        if ctype == "text/html":
            html_part = msg.get_content()
        else:
            text_part = str(msg.get_content())

    source = _detect_source(sender, subject, html_part or text_part)
    vacancies: list[Vacancy] = []
    seen_urls: set[str] = set()

    if html_part:
        parser = _CardExtractor()
        parser.feed(html_part)
        chunks = parser._text_chunks
        job_blocks = [b for b in parser.blocks if _is_job_link(b["href"], b["text"])]
        for pos, blk in enumerate(job_blocks):
            href = blk["href"]
            title = blk["text"]
            if href in seen_urls:
                continue
            seen_urls.add(href)

            idx = blk["chunk_idx"]
            next_idx = job_blocks[pos + 1]["chunk_idx"] if pos + 1 < len(job_blocks) else len(chunks)
            context_slice = " ".join(chunks[idx : min(len(chunks), idx + 10, next_idx)])
            salary_obj = parse_monthly_salary_inr(context_slice)
            location = _extract_location(context_slice)
            company = _extract_company(context_slice, title, location)

            vacancies.append(
                Vacancy(
                    title=title,
                    company=company,
                    location=location,
                    salary_text=salary_obj.raw_text if salary_obj else None,
                    apply_url=href,
                    source=source,
                    email_uid=uid,
                    email_subject=subject,
                    raw_snippet=context_slice[:300],
                )
            )

    if not vacancies and text_part:
        urls = re.findall(r"https?://[^\s<>\"')]+", text_part)
        for u in urls:
            if any(bad in u.lower() for bad in _IGNORE_URL_TERMS):
                continue
            if any(hint in u.lower() for hint in _JOB_URL_HINTS):
                salary_obj = parse_monthly_salary_inr(text_part)
                vacancies.append(
                    Vacancy(
                        title=subject[:100] or "Job Alert",
                        company="See Email",
                        location=_extract_location(text_part),
                        salary_text=salary_obj.raw_text if salary_obj else None,
                        apply_url=u,
                        source=source,
                        email_uid=uid,
                        email_subject=subject,
                        raw_snippet=" ".join(text_part.split())[:300],
                    )
                )
                break

    return vacancies
