import re
import unicodedata
from src.config import CandidateProfile
from src.models import MatchDecision, Vacancy
from src.salary_parser import parse_monthly_salary_inr

_MIN_EXP_PATTERN = re.compile(r"\b(\d+)\s*(?:\+|to\s*\d+|-\s*\d+)?\s*(?:years?|yrs?)\b", re.IGNORECASE)
_USD_SALARY_PATTERN = re.compile(r"\$\s*\d")
_FOREIGN_LOC_PATTERN = re.compile(
    r"\b(?:usa|united\s+states|mechanicsburg|california|texas|new\s+york|london|uk|canada)\b",
    re.IGNORECASE,
)

_LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    "ahmedabad": ("ahmedabad", "ahemdabad", "ahmadabad"),
    "gandhinagar": ("gandhinagar", "gandhi nagar"),
    "gift city": ("gift city", "giftcity"),
    "remote": ("remote", "work from home", "wfh"),
}


def _fold_ascii(text: str) -> str:
    """Normalizes Unicode diacritics (e.g., Gāndhīnagar -> gandhinagar) for reliable matching."""
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()


def _has_keyword(text: str, keyword: str, allow_plural: bool = False) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    # Use word-boundary matching around alphanumeric edges so 'hr'/'sr'/'php'/'node'/'sales'
    # never falsely match partial words or unrelated substrings.
    prefix = r"\b" if kw[0].isalnum() else ""
    plural = "s?" if (allow_plural and len(kw) > 3 and kw[-1].isalpha()) else ""
    suffix = r"\b" if kw[-1].isalnum() else ""
    return bool(re.search(f"{prefix}{re.escape(kw)}{plural}{suffix}", text, re.IGNORECASE))


def _match_locations(loc_text: str, target_locations: tuple[str, ...]) -> list[str]:
    folded = _fold_ascii(loc_text)
    matched: list[str] = []
    for target in target_locations:
        t_norm = _fold_ascii(target).strip()
        aliases = _LOCATION_ALIASES.get(t_norm, (t_norm,))
        if any(_has_keyword(folded, alias) for alias in aliases):
            matched.append(target)
    return matched


def evaluate_vacancy(vacancy: Vacancy, profile: CandidateProfile | None = None) -> MatchDecision:
    """Evaluates whether a vacancy matches role, target location (incl. diacritics/remote), and >= 25k/mo budget."""
    prof = profile or CandidateProfile()
    title_l = _fold_ascii(vacancy.title)
    loc_only_l = _fold_ascii(vacancy.location)
    loc_l = _fold_ascii(f"{vacancy.location} {vacancy.raw_snippet}")
    combined_l = _fold_ascii(f"{vacancy.title} {vacancy.raw_snippet}")

    for bad in prof.excluded_keywords:
        if _has_keyword(title_l, bad):
            return MatchDecision(False, (), f"Excluded title keyword: '{bad.strip()}'")

    for exp_match in _MIN_EXP_PATTERN.finditer(combined_l):
        min_yrs = int(exp_match.group(1))
        if min_yrs > prof.max_experience_years:
            return MatchDecision(False, (), f"Requires {min_yrs}+ years experience (> {prof.max_experience_years})")

    matched_roles = [kw.strip() for kw in prof.role_keywords if _has_keyword(title_l, kw, allow_plural=True)]
    if not matched_roles:
        return MatchDecision(False, (), "Role title does not match target Flutter/Full-Stack/SDE keywords")

    # Check primary location field first when populated (avoids false hits from snippets); fall back to snippet.
    matched_locs = _match_locations(loc_only_l, prof.target_locations) if loc_only_l.strip() else []
    if not matched_locs and not loc_only_l.strip():
        matched_locs = _match_locations(loc_l, prof.target_locations)
    elif not matched_locs and _match_locations(vacancy.title, prof.target_locations):
        # Handle titles like "Dot Net Developer - Ahemdabad" where city appears in title
        matched_locs = _match_locations(vacancy.title, prof.target_locations)

    if not matched_locs:
        return MatchDecision(False, (), f"Location '{vacancy.location}' outside target ({', '.join(prof.target_locations)})")

    if _FOREIGN_LOC_PATTERN.search(loc_only_l) or _USD_SALARY_PATTERN.search(vacancy.salary_text or ""):
        return MatchDecision(False, (), f"Non-India vacancy excluded ({vacancy.location})")

    salary_source = vacancy.salary_text or vacancy.raw_snippet
    parsed_salary = parse_monthly_salary_inr(salary_source)
    if parsed_salary is not None:
        if parsed_salary.max_monthly_inr < prof.min_monthly_salary_inr:
            return MatchDecision(
                False,
                (),
                f"Salary below budget ({parsed_salary.max_monthly_inr:,}/mo < {prof.min_monthly_salary_inr:,}/mo)",
                parsed_salary=parsed_salary,
            )
        reasons = (
            f"role:{matched_roles[0]}",
            f"location:{matched_locs[0]}",
            f"salary:{parsed_salary.max_monthly_inr}/mo",
        )
        return MatchDecision(True, reasons, None, parsed_salary=parsed_salary)

    if prof.strict_require_salary:
        return MatchDecision(False, (), "Salary not disclosed and strict_require_salary is enabled")

    return MatchDecision(
        True,
        (f"role:{matched_roles[0]}", f"location:{matched_locs[0]}", "salary:not_disclosed"),
        None,
        parsed_salary=None,
    )
