import re
from src.config import CandidateProfile
from src.models import MatchDecision, Vacancy
from src.salary_parser import parse_monthly_salary_inr

_MIN_EXP_PATTERN = re.compile(r"\b(\d+)\s*(?:\+|to\s*\d+|-\s*\d+)?\s*(?:years?|yrs?)\b", re.IGNORECASE)


def evaluate_vacancy(vacancy: Vacancy, profile: CandidateProfile | None = None) -> MatchDecision:
    """Evaluates whether a vacancy matches role, Ahmedabad/Gandhinagar location, and >= 25k/mo budget."""
    prof = profile or CandidateProfile()
    title_l = vacancy.title.lower()
    loc_l = f"{vacancy.location} {vacancy.raw_snippet}".lower()
    combined_l = f"{vacancy.title} {vacancy.raw_snippet}".lower()

    for bad in prof.excluded_keywords:
        if bad in title_l:
            return MatchDecision(False, (), f"Excluded title keyword: '{bad.strip()}'")

    for exp_match in _MIN_EXP_PATTERN.finditer(combined_l):
        min_yrs = int(exp_match.group(1))
        if min_yrs > prof.max_experience_years:
            return MatchDecision(False, (), f"Requires {min_yrs}+ years experience (> {prof.max_experience_years})")

    matched_roles = [kw.strip() for kw in prof.role_keywords if kw in title_l]
    if not matched_roles:
        return MatchDecision(False, (), "Role title does not match target Flutter/Full-Stack/SDE keywords")

    matched_locs = [loc for loc in prof.target_locations if loc in loc_l]
    if not matched_locs:
        return MatchDecision(False, (), f"Location '{vacancy.location}' outside target ({', '.join(prof.target_locations)})")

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
