from email.message import EmailMessage
from src.email_parser import parse_job_alert_email


def _build_html_email(subject: str, sender: str, html_body: str) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = "candidate@example.com"
    msg["Date"] = "Tue, 15 Dec 2026 10:00:00 +0530"
    msg.set_content("View HTML version")
    msg.add_alternative(html_body, subtype="html")
    return msg.as_bytes()


def test_parses_glassdoor_job_alert_email_cards():
    html = """
    <html><body>
      <div>New jobs matching your alert in Ahmedabad:</div>
      <table>
        <tr><td>
          <a href="https://www.glassdoor.co.in/partner/jobListing.htm?pos=101&ao=123&jobListingId=100991">
            Flutter Developer
          </a>
          <p>FinTech Labs · Ahmedabad, Gujarat · ₹30,000 - ₹45,000 a month</p>
        </td></tr>
        <tr><td>
          <a href="https://www.glassdoor.co.in/partner/jobListing.htm?pos=102&jobListingId=100992">
            Junior React Developer
          </a>
          <p>Small Agency · Gandhinagar · ₹15,000 a month</p>
        </td></tr>
      </table>
      <a href="https://www.glassdoor.co.in/alerts/unsubscribe">Unsubscribe</a>
    </body></html>
    """
    raw = _build_html_email(
        "2 new Flutter Developer jobs in Ahmedabad",
        "Glassdoor Jobs <noreply@glassdoor.com>",
        html,
    )
    vacancies = parse_job_alert_email(raw, uid="101")
    assert len(vacancies) == 2
    assert vacancies[0].title == "Flutter Developer"
    assert vacancies[0].source == "glassdoor"
    assert "ahmedabad" in vacancies[0].location.lower()
    assert "30,000" in (vacancies[0].salary_text or "")
    assert "100991" in vacancies[0].apply_url
    assert all("unsubscribe" not in v.apply_url.lower() for v in vacancies)


def test_parses_linkedin_and_naukri_job_links():
    html = """
    <html><body>
      <div>
        <a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc">
          Full Stack Developer (React + Node.js)
        </a>
        <span>InfoPulse Pvt Ltd - GIFT City, Gandhinagar · 4.2 LPA</span>
      </div>
    </body></html>
    """
    raw = _build_html_email(
        "Full Stack Developer: InfoPulse Pvt Ltd and more",
        "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
        html,
    )
    vacancies = parse_job_alert_email(raw, uid="202")
    assert len(vacancies) == 1
    assert vacancies[0].source == "linkedin"
    assert vacancies[0].title == "Full Stack Developer (React + Node.js)"
    assert "4.2 LPA" in (vacancies[0].salary_text or "")
