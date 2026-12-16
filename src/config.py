from dataclasses import dataclass
import os


@dataclass(frozen=True)
class CandidateProfile:
    min_monthly_salary_inr: int = 25000
    target_locations: tuple[str, ...] = (
        "ahmedabad",
        "gandhinagar",
        "gift city",
        "remote",
    )
    role_keywords: tuple[str, ...] = (
        "flutter",
        "dart",
        "react",
        "next.js",
        "nextjs",
        "mern",
        "three.js",
        "full stack",
        "full-stack",
        "fullstack",
        "frontend",
        "front-end",
        "backend",
        "back-end",
        "node.js",
        "nodejs",
        "node",
        "nestjs",
        "express",
        "typescript",
        "javascript",
        "software developer",
        "software engineer",
        "software dev",
        "sde",
        "mobile developer",
        "mobile app",
        "app developer",
        "web developer",
        "ai engineer",
        "ai developer",
        "ai automation",
        "forward deployed engineer",
        "python developer",
        "python engineer",
        "associate software",
        "junior developer",
        "graduate engineer",
        "apprentice",
    )
    excluded_keywords: tuple[str, ...] = (
        "senior",
        "sr.",
        "sr",
        "lead",
        "tech lead",
        "team lead",
        "staff",
        "principal",
        "architect",
        "manager",
        "director",
        "vp",
        "telecaller",
        "bpo",
        "sales",
        "business development",
        "bde",
        "recruiter",
        "hr",
        "human resource",
        "accountant",
        "graphic designer",
        "wordpress",
        "shopify",
        "php",
        "laravel",
    )
    max_experience_years: int = 2
    strict_require_salary: bool = False


def load_profile_from_env() -> CandidateProfile:
    min_salary = int(os.getenv("MIN_MONTHLY_SALARY_INR", "25000"))
    raw_locs = os.getenv("TARGET_LOCATIONS", "ahmedabad,gandhinagar,gift city,remote")
    locs = tuple(loc.strip().lower() for loc in raw_locs.split(",") if loc.strip())
    strict_sal = os.getenv("STRICT_REQUIRE_SALARY", "false").lower() == "true"
    return CandidateProfile(
        min_monthly_salary_inr=min_salary,
        target_locations=locs or ("ahmedabad", "gandhinagar", "gift city", "remote"),
        strict_require_salary=strict_sal,
    )
