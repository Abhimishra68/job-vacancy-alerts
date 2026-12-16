from src.salary_parser import parse_monthly_salary_inr
from src.matcher import evaluate_vacancy
from src.models import Vacancy


def test_rejects_monthly_salary_below_25k():
    parsed = parse_monthly_salary_inr("₹18,000 - ₹22,000 a month")
    assert parsed is not None
    assert parsed.max_monthly_inr == 22000
    assert parsed.min_monthly_inr == 18000

    v = Vacancy(
        title="Junior Flutter Developer",
        company="Local Tech Pvt Ltd",
        location="Ahmedabad, Gujarat",
        salary_text="₹18,000 - ₹22,000 a month",
        apply_url="https://www.glassdoor.co.in/job-listing/123",
        source="glassdoor",
    )
    decision = evaluate_vacancy(v)
    assert decision.matched is False
    assert "salary" in (decision.reject_reason or "").lower()


def test_rejects_lpa_below_3_lpa_equivalent_to_under_25k_per_month():
    parsed = parse_monthly_salary_inr("2.4 LPA")
    assert parsed is not None
    assert parsed.max_monthly_inr == 20000

    v = Vacancy(
        title="React Developer",
        company="Startup X",
        location="Gandhinagar, Gujarat",
        salary_text="2.4 LPA",
        apply_url="https://www.linkedin.com/jobs/view/999",
        source="linkedin",
    )
    decision = evaluate_vacancy(v)
    assert decision.matched is False
    assert "salary" in (decision.reject_reason or "").lower()


def test_accepts_salary_at_or_above_25k_month_and_3_lpa():
    assert parse_monthly_salary_inr("₹25,000 a month").max_monthly_inr == 25000
    assert parse_monthly_salary_inr("3.6 LPA").max_monthly_inr == 30000
    assert parse_monthly_salary_inr("₹20,000 - ₹35,000 per month").max_monthly_inr == 35000

    v = Vacancy(
        title="Full Stack Developer (React / Node.js)",
        company="Ahmedabad FinTech",
        location="GIFT City, Gandhinagar",
        salary_text="3.6 LPA",
        apply_url="https://www.glassdoor.co.in/job-listing/456",
        source="glassdoor",
    )
    decision = evaluate_vacancy(v)
    assert decision.matched is True
    assert decision.reject_reason is None


def test_accepts_undisclosed_salary_when_role_and_location_match():
    v = Vacancy(
        title="Flutter Developer",
        company="Ooumph Tech",
        location="Ahmedabad, Gujarat",
        salary_text=None,
        apply_url="https://www.naukri.com/job-listings-123",
        source="naukri",
    )
    decision = evaluate_vacancy(v)
    assert decision.matched is True


def test_rejects_other_cities_outside_ahmedabad_gandhinagar():
    v = Vacancy(
        title="Flutter Developer",
        company="Pune Studio",
        location="Pune, Maharashtra",
        salary_text="6 LPA",
        apply_url="https://www.glassdoor.co.in/job-listing/789",
        source="glassdoor",
    )
    decision = evaluate_vacancy(v)
    assert decision.matched is False
    assert "location" in (decision.reject_reason or "").lower()


def test_rejects_unrelated_roles_and_high_experience_roles():
    sales = Vacancy(
        title="Business Development Executive",
        company="ABC Corp",
        location="Ahmedabad",
        salary_text="4 LPA",
        apply_url="https://example.com/1",
        source="naukri",
    )
    senior = Vacancy(
        title="Senior React Developer (5+ years)",
        company="ABC Corp",
        location="Ahmedabad",
        salary_text="12 LPA",
        apply_url="https://example.com/2",
        source="linkedin",
    )
    assert evaluate_vacancy(sales).matched is False
    assert evaluate_vacancy(senior).matched is False


def test_parses_glassdoor_shorthand_k_and_l_without_month_or_lpa():
    low_k = parse_monthly_salary_inr("DevAhmedabad₹12K - ₹18K (Employer Est.)")
    assert low_k is not None
    assert low_k.max_monthly_inr == 18000

    ok_k = parse_monthly_salary_inr("Full Stack DeveloperAhmedabad₹30K - ₹65K (Employer Est.)")
    assert ok_k is not None
    assert ok_k.min_monthly_inr == 30000
    assert ok_k.max_monthly_inr == 65000

    low_l = parse_monthly_salary_inr("React DevAhmedabad₹1.8L - ₹2.4L (Glassdoor Est.)")
    assert low_l is not None
    assert low_l.max_monthly_inr == 20000

    ok_l = parse_monthly_salary_inr("WidleJavaScript DeveloperAhmedabad₹2L - ₹5L (Glassdoor Est.)")
    assert ok_l is not None
    assert ok_l.max_monthly_inr == 41667

    assert evaluate_vacancy(
        Vacancy("Flutter Developer", "Co", "Ahmedabad", "₹12K - ₹18K (Employer Est.)", "https://x.com/1", "glassdoor")
    ).matched is False
    assert evaluate_vacancy(
        Vacancy("Flutter Developer", "Co", "Ahmedabad", "₹1.8L - ₹2.4L (Glassdoor Est.)", "https://x.com/2", "glassdoor")
    ).matched is False


def test_parses_mixed_k_to_l_monthly_range_and_matches_diacritics_and_remote():
    mixed = parse_monthly_salary_inr("₹50K - ₹1L (Employer Est.)")
    assert mixed is not None
    assert mixed.min_monthly_inr == 50000
    assert mixed.max_monthly_inr == 100000

    # Company 'SalesUP' must not trigger 'sales' title exclusion; Remote must match
    remote_fs = Vacancy(
        title="Software Engineer - Full Stack",
        company="SalesUP",
        location="Remote",
        salary_text="₹30K - ₹40K",
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?jobListingId=900111",
        source="glassdoor",
    )
    assert evaluate_vacancy(remote_fs).matched is True

    # Glassdoor spells Gandhinagar with Unicode macrons: Gāndhīnagar
    macron_loc = Vacancy(
        title="Software Developers (Next.js, Node.js)",
        company="Learn2Code",
        location="Gāndhīnagar, Gujarat",
        salary_text=None,
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?jobListingId=900112",
        source="glassdoor",
    )
    assert evaluate_vacancy(macron_loc).matched is True

    # Foreign US/USD listings must still be rejected
    us_job = Vacancy(
        title="Full Stack Developer",
        company="Deloitte",
        location="Mechanicsburg, PA",
        salary_text="$79K - $1L",
        apply_url="https://www.glassdoor.co.in/partner/jobListing.htm?jobListingId=900113",
        source="glassdoor",
    )
    assert evaluate_vacancy(us_job).matched is False

