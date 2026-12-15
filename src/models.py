from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SalaryRange:
    min_monthly_inr: int
    max_monthly_inr: int
    raw_text: str


@dataclass(frozen=True)
class Vacancy:
    title: str
    company: str
    location: str
    salary_text: Optional[str]
    apply_url: str
    source: str
    email_uid: str = ""
    email_subject: str = ""
    raw_snippet: str = ""
    posted_ago: Optional[str] = None
    is_fresh: bool = False


@dataclass(frozen=True)
class MatchDecision:
    matched: bool
    reasons: tuple[str, ...]
    reject_reason: Optional[str] = None
    parsed_salary: Optional[SalaryRange] = None
