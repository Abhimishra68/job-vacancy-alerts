import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlparse
from src.models import Vacancy

_LINKEDIN_JOB_RE = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?]*-)?(\d+)", re.IGNORECASE)
_DEVGLOBAL_JOB_RE = re.compile(r"devglobaljobs\.com/jobs/detail/(\d+)", re.IGNORECASE)
_SMARTRECRUITERS_JOB_RE = re.compile(r"smartrecruiters\.com/([^/]+)/([A-Za-z0-9_-]+)", re.IGNORECASE)


def canonical_vacancy_key(v: Vacancy) -> str:
    parsed = urlparse(v.apply_url)
    qs = {k.lower(): vals for k, vals in parse_qs(parsed.query).items()}
    if "joblistingid" in qs and qs["joblistingid"]:
        raw = f"glassdoor:{qs['joblistingid'][0]}"
    elif "jk" in qs and qs["jk"]:
        raw = f"indeed:{qs['jk'][0]}"
    elif (m_li := _LINKEDIN_JOB_RE.search(v.apply_url)):
        raw = f"linkedin:{m_li.group(1)}"
    elif (m_dg := _DEVGLOBAL_JOB_RE.search(v.apply_url)):
        raw = f"devglobal:{m_dg.group(1)}"
    elif (m_sr := _SMARTRECRUITERS_JOB_RE.search(v.apply_url)):
        raw = f"smartrecruiters:{m_sr.group(1).lower()}:{m_sr.group(2)}"
    else:
        base = f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"
        raw = f"{base}|{v.title.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.last_uid: int = 0
        self.seen_keys: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        self.last_uid = int(data.get("last_uid", 0))
        self.seen_keys = set(data.get("seen_keys", []))

    def is_seen(self, v: Vacancy) -> bool:
        return canonical_vacancy_key(v) in self.seen_keys

    def mark_seen(self, v: Vacancy) -> None:
        self.seen_keys.add(canonical_vacancy_key(v))

    def advance_uid(self, uid_str: str) -> None:
        if uid_str.isdigit():
            uid_val = int(uid_str)
            if uid_val > self.last_uid:
                self.last_uid = uid_val

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Keep bounded most recent 2000 keys so state file stays small in GitHub Actions
        keys_list = sorted(self.seen_keys)[-2000:]
        payload = {
            "last_uid": self.last_uid,
            "seen_keys": keys_list,
        }
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
