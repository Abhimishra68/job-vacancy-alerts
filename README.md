# 24/7 First-Mover Job Vacancy Alerts (Live Feeds + Gmail IMAP -> Filter -> Telegram)

Standalone automated job-alert pipeline built using **Red -> Green TDD**, running every **10 minutes on off-peak minutes** (`3,13,23,33,43,53 * * * *`) on GitHub Actions (avoiding `:00/:05/:15/:30` queue drops) even when your laptop is shut down.

## First-Mover Vacancy Sources
1. **Real-Time Live Feeds (`src/realtime_feeds.py`, `--realtime`):**
   - **LinkedIn Past-Hour Live Search (`f_TPR=r3600&sortBy=DD`):** Polls brand-new Ahmedabad developer roles and flags fresh matches with **`⚡ FIRST-MOVER ALERT`**.
   - **DevGlobalJobs Live India API (`country=in`):** Keyless JSON feed filtered for Ahmedabad/Gandhinagar tech postings.
   - **Direct Company ATS Boards (`ats_boards.json`):** Keyless SmartRecruiters, Greenhouse, Lever, and Workable JSON endpoints.
2. **Gmail IMAP Alerts (`src/imap_fetcher.py`):**
   - Scans Glassdoor, LinkedIn, Indeed, Naukri, Internshala, Wellfound, and Hirist alert emails read-only (`BODY.PEEK[]`), deduplicated across sources.

## Filtering Rules
- **Roles:** Flutter, Dart, React, Next.js, MERN, Full-Stack, Frontend, Backend, Node.js, NestJS, TypeScript, Software Developer/Engineer, SDE, AI Engineer/Developer, Forward Deployed Engineer, Python Developer, Mobile/Web Developer, Apprentice (`<= 2` years experience; excludes Senior/Lead/Manager/Sales/BPO).
- **Locations:** `Ahmedabad`, `Gandhinagar` (including Unicode `Gāndhīnagar`), `GIFT City`, and `Remote` (India).
- **Budget Restriction:** Strictly rejects any vacancy disclosing salary **below ₹25,000/month** (or `< 3.0 LPA`).

## Public-Repository Security Architecture
1. **Zero Secrets in Git or History:** Credentials (`GMAIL_USER`, `GMAIL_APP_PASSWORD`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) exist only in GitHub Encrypted Secrets (libsodium sealed-box encrypted at rest) and gitignored local `.env`.
2. **Error & Traceback Secret Sanitization (`src/security.py`):** `sanitize_text(...)` strips Telegram bot tokens, emails, and secret values before raising `RuntimeError(... from None)` so failed network/IMAP exceptions never leak credentials into public Actions logs.
3. **Hardened CI/CD Workflow (`.github/workflows/vacancy-watch.yml`):**
   - Pinned third-party Actions (`actions/checkout`, `actions/setup-python`) to immutable 40-char commit SHAs.
   - No `pull_request` / `pull_request_target` triggers (fork PRs can never access secrets).
   - Repo + branch execution guard (`github.repository == 'Abhimishra68/job-vacancy-alerts' && github.ref == 'refs/heads/main'`).
   - Least-privilege `permissions`, `concurrency` lock, `5`-minute `timeout-minutes`, and `env:` input validation (`^[1-9][0-9]*$`) preventing shell injection.
   - CI logs print only summary counts—never email addresses, job links, or tokens.
4. **Hash-Only State Tracking (`state/seen_jobs.json`):** Stores only `last_uid` integer and 24-hex SHA-256 vacancy hashes (zero URLs, titles, or PII).

## Recommended Operational Defense-in-Depth
- For maximum account isolation, use a dedicated job-alerts-only Gmail inbox (instead of your primary banking/personal Gmail) so even a compromised IMAP App Password can never touch unrelated personal emails.

## Local Setup & Testing
```bash
python -m pytest -v
python -m src.runner --realtime --skip-gmail --dry-run   # Test live feeds cleanly
python -m src.runner --days 30 --dry-run                 # Backfill older emails safely
python -m src.runner --use-since-uid --days 1 --realtime # Incremental live + new email poll
```
