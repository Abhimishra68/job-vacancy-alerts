import re
from typing import Optional
from src.models import SalaryRange

_LPA_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:[-–to]+\s*(\d+(?:\.\d+)?)\s*)?(?:lpa|l\.p\.a\.|lakhs?\s*(?:per\s*annum|p\.?a\.?|/\s*y(?:ea)?r)?)",
    re.IGNORECASE,
)

_ANNUAL_INR_PATTERN = re.compile(
    r"(?:₹|rs\.?|inr)\s*(\d[\d,]{4,})\s*(?:[-–to]+\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]{4,})\s*)?(?:per\s*year|p\.?a\.?|/\s*y(?:ea)?r|annum|yearly)",
    re.IGNORECASE,
)

_MONTHLY_PATTERN = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?\s*(?:[-–to]+\s*(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?)?\s*(?:/\s*mo(?:nth)?|per\s*month|a\s*month|p\.?m\.?|monthly)",
    re.IGNORECASE,
)

_RUPEE_K_TO_L_PATTERN = re.compile(
    r"(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)\s*K\b\s*[-–to]+\s*(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)\s*L\b",
    re.IGNORECASE,
)

_RUPEE_L_PATTERN = re.compile(
    r"(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)\s*L\b(?:\s*[-–to]+\s*(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)\s*L\b)?",
    re.IGNORECASE,
)

_RUPEE_K_PATTERN = re.compile(
    r"(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)\s*K\b(?:\s*[-–to]+\s*(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)\s*K\b)?",
    re.IGNORECASE,
)


def _to_int(num_str: str, has_k: bool = False) -> int:
    val = float(num_str.replace(",", ""))
    if has_k or val < 200:
        # e.g., "25k" or "25 - 35k a month"
        if has_k:
            val *= 1000
    return int(round(val))


def parse_monthly_salary_inr(text: Optional[str]) -> Optional[SalaryRange]:
    """Extracts monthly INR min/max from LPA, yearly, or monthly compensation text."""
    if not text or not text.strip():
        return None

    clean = " ".join(text.split())

    m_lpa = _LPA_PATTERN.search(clean)
    if m_lpa:
        low_lakh = float(m_lpa.group(1))
        high_lakh = float(m_lpa.group(2)) if m_lpa.group(2) else low_lakh
        return SalaryRange(
            min_monthly_inr=int(round((low_lakh * 100_000) / 12)),
            max_monthly_inr=int(round((high_lakh * 100_000) / 12)),
            raw_text=m_lpa.group(0).strip(),
        )

    m_annual = _ANNUAL_INR_PATTERN.search(clean)
    if m_annual:
        low_yr = float(m_annual.group(1).replace(",", ""))
        high_yr = float(m_annual.group(2).replace(",", "")) if m_annual.group(2) else low_yr
        return SalaryRange(
            min_monthly_inr=int(round(low_yr / 12)),
            max_monthly_inr=int(round(high_yr / 12)),
            raw_text=m_annual.group(0).strip(),
        )

    m_month = _MONTHLY_PATTERN.search(clean)
    if m_month:
        high_is_k = bool(m_month.group(4))
        low_is_k = bool(m_month.group(2)) or (high_is_k and float(m_month.group(1).replace(",", "")) < 500)
        low_mo = _to_int(m_month.group(1), low_is_k)
        high_mo = _to_int(m_month.group(3), high_is_k) if m_month.group(3) else low_mo
        return SalaryRange(
            min_monthly_inr=min(low_mo, high_mo),
            max_monthly_inr=max(low_mo, high_mo),
            raw_text=m_month.group(0).strip(),
        )

    m_k_to_l = _RUPEE_K_TO_L_PATTERN.search(clean)
    if m_k_to_l:
        # Glassdoor monthly ranges like "₹50K - ₹1L" or "₹25K - ₹2L" mean 50k..100k / month
        low_mo = int(round(float(m_k_to_l.group(1)) * 1000))
        high_mo = int(round(float(m_k_to_l.group(2)) * 100_000))
        return SalaryRange(
            min_monthly_inr=min(low_mo, high_mo),
            max_monthly_inr=max(low_mo, high_mo),
            raw_text=m_k_to_l.group(0).strip(),
        )

    m_rl = _RUPEE_L_PATTERN.search(clean)
    if m_rl:
        low_lakh = float(m_rl.group(1))
        high_lakh = float(m_rl.group(2)) if m_rl.group(2) else low_lakh
        return SalaryRange(
            min_monthly_inr=int(round((low_lakh * 100_000) / 12)),
            max_monthly_inr=int(round((high_lakh * 100_000) / 12)),
            raw_text=m_rl.group(0).strip(),
        )

    m_rk = _RUPEE_K_PATTERN.search(clean)
    if m_rk:
        low_mo = int(round(float(m_rk.group(1)) * 1000))
        high_mo = int(round(float(m_rk.group(2)) * 1000)) if m_rk.group(2) else low_mo
        return SalaryRange(
            min_monthly_inr=min(low_mo, high_mo),
            max_monthly_inr=max(low_mo, high_mo),
            raw_text=m_rk.group(0).strip(),
        )

    return None
