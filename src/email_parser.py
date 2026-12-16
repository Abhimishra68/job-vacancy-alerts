from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
import re
from typing import Optional
import unicodedata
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
    "rjtredirect",
    "updateprofile",
    "feedback.php",
    "fakejobtrend",
    "/durl/",
    "mnjuser/recommendedjobs",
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
    "see more jobs",
    "view all jobs",
    "view all recommendations",
    "unsubscribe",
    "learn more",
    "manage alerts",
    "view in browser",
    "create",
    "glassdoor",
    "get app",
    "update profile",
    "report a problem",
    "security advice",
    "go to ->",
}

_LOC_HINT = re.compile(
    r"(ahmedabad|ahemdabad|gandhinagar|gift\s*city|gujarat|bengaluru|bangalore|pune|mumbai|delhi|hyderabad|remote|india)",
    re.IGNORECASE,
)

_RATING_ONLY_RE = re.compile(r"^\d(?:\.\d)?\s*[★*]$")
_TRAILING_RATING_RE = re.compile(r"\s+\d(?:\.\d)?\s*[★*]$")
_POSTED_AGE_RE = re.compile(
    r"^(?:just\s+posted|today|\d+\s*[smhd]\+?|\d+\s*(?:minutes?|hours?|days?)\s+ago)$",
    re.IGNORECASE,
)
_FRESH_AGE_RE = re.compile(
    r"^(?:just\s+posted|today|\d+\s*[sm]|[1-3]\s*h|\d+\s*minutes?\s+ago|[1-3]\s*hours?\s+ago)$",
    re.IGNORECASE,
)
_BLOCK_TAGS = ("tr", "div", "p", "li", "td", "th", "br", "h1", "h2", "h3", "h4", "table")


def _fold_ascii(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


class _CardExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[dict] = []
        self._in_a = False
        self._cur_href: str = ""
        self._cur_a_segs: list[str] = []
        self._cur_a_buf: list[str] = []
        self._text_chunks: list[str] = []
        self._skip_depth = 0

    def _flush_a_seg(self) -> None:
        seg = " ".join("".join(self._cur_a_buf).split())
        if seg:
            self._cur_a_segs.append(seg)
        self._cur_a_buf = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if t == "a":
            href = dict(attrs).get("href") or ""
            self._in_a = True
            self._cur_href = href.strip()
            self._cur_a_segs = []
            self._cur_a_buf = []
        elif self._in_a and t in _BLOCK_TAGS:
            self._flush_a_seg()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "a" and self._in_a:
            self._flush_a_seg()
            link_text = " ".join(self._cur_a_segs)
            self.blocks.append(
                {
                    "type": "link",
                    "href": self._cur_href,
                    "text": link_text,
                    "segments": list(self._cur_a_segs),
                    "chunk_idx": len(self._text_chunks),
                }
            )
            if link_text:
                self._text_chunks.append(link_text)
            self._in_a = False
            self._cur_href = ""
            self._cur_a_segs = []
            self._cur_a_buf = []
        elif self._in_a and t in _BLOCK_TAGS:
            self._flush_a_seg()
        elif t in _BLOCK_TAGS:
            self._text_chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_a:
            self._cur_a_buf.append(data)
        else:
            cleaned = " ".join(data.split())
            if cleaned:
                self._text_chunks.append(cleaned)


def _detect_source(sender: str, subject: str, body: str) -> str:
    hay = f"{sender} {subject} {body[:500]}".lower()
    for name in ("glassdoor", "linkedin", "naukri", "indeed", "internshala", "wellfound", "foundit", "hirist", "instahyre"):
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
    # Ignore Glassdoor generic search-results and bare homepage footer links
    if "glassdoor." in href_l:
        if "_srch_" in href_l or "srch_il." in href_l:
            return False
        if "joblisting" not in href_l and "/job-listing/" not in href_l and "/job/" not in href_l:
            return False
    return any(hint in href_l for hint in _JOB_URL_HINTS)


def _extract_location(context: str) -> str:
    folded = _fold_ascii(context)
    m = _LOC_HINT.search(folded)
    if not m:
        return ""
    for part in re.split(r"[·|\n]", context):
        if _LOC_HINT.search(_fold_ascii(part)):
            return " ".join(part.split())[:80]
    start = max(0, m.start() - 18)
    end = min(len(context), m.end() + 20)
    snippet = context[start:end].strip(" ·-|\n\t,")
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


def _parse_structured_card_segments(segments: list[str]) -> Optional[dict]:
    """
    Parses multi-cell job cards wrapped inside a single <a> tag (the standard Glassdoor email DOM):
      ['SalesUP 2.9 ★', 'Software Engineer - Full Stack', 'Remote', '₹30K - ₹40K (Glassdoor Est.)', 'Easy Apply', '3d']
      ['SalesUP', '2.9 ★', 'Software Engineer - Full Stack', 'Remote', '₹30K - ₹40K (Glassdoor Est.)', 'Easy Apply']
    Returns None when the anchor is a normal single-line title link.
    """
    cleaned = [s.strip() for s in segments if s and s.strip() and not _RATING_ONLY_RE.match(s.strip())]
    if len(cleaned) < 3:
        return None

    company = _TRAILING_RATING_RE.sub("", cleaned[0]).strip() or "Unknown Company"
    title = cleaned[1].strip()
    location = cleaned[2].strip()
    rest = cleaned[3:]

    salary_text: Optional[str] = None
    posted_ago: Optional[str] = None
    is_fresh = False

    for seg in rest:
        low = seg.lower().strip()
        if low in ("easy apply", "apply now", "new"):
            continue
        if _POSTED_AGE_RE.match(seg):
            posted_ago = seg
            if _FRESH_AGE_RE.match(seg):
                is_fresh = True
            continue
        if not salary_text:
            parsed_sal = parse_monthly_salary_inr(seg)
            if parsed_sal:
                salary_text = parsed_sal.raw_text
            elif "$" in seg and re.search(r"\$\s*\d", seg):
                salary_text = seg[:60]

    # Guard against 3-segment cards whose 3rd segment is a posted age (no location)
    if _POSTED_AGE_RE.match(location):
        posted_ago = location
        is_fresh = bool(_FRESH_AGE_RE.match(location))
        location = ""

    return {
        "company": company[:80],
        "title": title[:160],
        "location": location[:80],
        "salary_text": salary_text,
        "posted_ago": posted_ago,
        "is_fresh": is_fresh,
        "snippet": " · ".join(cleaned)[:300],
    }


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
            if href in seen_urls:
                continue
            seen_urls.add(href)

            structured = _parse_structured_card_segments(blk.get("segments", []))
            if structured is not None:
                vacancies.append(
                    Vacancy(
                        title=structured["title"],
                        company=structured["company"],
                        location=structured["location"],
                        salary_text=structured["salary_text"],
                        apply_url=href,
                        source=source,
                        email_uid=uid,
                        email_subject=subject,
                        raw_snippet=structured["snippet"],
                        posted_ago=structured["posted_ago"],
                        is_fresh=structured["is_fresh"],
                    )
                )
                continue

            title = blk["text"]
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
