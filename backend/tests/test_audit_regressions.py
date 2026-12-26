import asyncio
import io
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.requests import Request

from ratelimit import SlidingWindowLimiter
from config import get_settings
from middleware import RateLimitMiddleware, UploadLimitMiddleware
from security import client_ip
from services.analyzer import compare_resume_to_job, extract_skills
from services.ats_service import score_resume
from services.resume_structurer import skill_evidence
from services.job_service import analyze_job_description


@pytest.mark.parametrize("text", [
    "I work in R&D", "I excel in my job", "A swift learner", "I express my ideas",
    "I react quickly", "No experience with Docker or Kubernetes",
])
def test_no_false_skills(text):
    assert extract_skills(text) == []


def test_real_skills_still_match():
    assert set(extract_skills("Skills: R, Swift, Excel, React, Express, Docker")) == {
        "r", "swift", "excel", "react", "express.js", "docker"}


def test_not_required_is_not_a_requirement():
    job = analyze_job_description("Requirements:\n- Python\nKubernetes is not required.")
    assert job["required_skills"] == ["python"]


def test_repeated_failed_logins_are_throttled(client):
    body = {"email": "nobody@example.com", "password": "wrong-password"}
    codes = [client.post("/auth/login", json=body).status_code for _ in range(11)]
    assert codes[-1] == 429


@pytest.mark.parametrize("text,expected", [
    ("I have no experience with Python.", []),
    ("Python is not required.", []),
    ("I have experience with Python.", ["python"]),
    ("I have no professional experience with Python", []),
    ("I don't have experience with Java", []),
    ("No experience with Docker, Kubernetes or AWS", []),
    ("I have worked with C, C++, Java and Python.", ["c", "c++", "java", "python"]),
    ("We raised a Series C round", []),
])
def test_sentences(text, expected):
    assert sorted(extract_skills(text)) == sorted(expected)


def test_negation_does_not_swallow_a_comma_list():
    assert {"python", "sql"} <= set(extract_skills("No experience with AWS, Python and SQL daily"))


def test_learning_is_not_demonstrated():
    result = compare_resume_to_job("I am currently learning Docker.", ["docker"], ["docker"])
    assert result["partial_skills"] and not result["strong_skills"]


JD = "Requirements:\n- Python\n- FastAPI"
STUDENT = "Asha\nasha@example.com\nSkills\nPython, FastAPI\nProjects\n- Built a REST API with Python and FastAPI for 40 users\nEducation\nB.Tech CSE"
JOB = "\nExperience\nIntern, Acme, 2025 - 2026\n- Developed Python services for 100 users"


def _part(resume, jd, name):
    return next(c["score"] for c in score_resume(resume, jd)["breakdown"] if c["component"] == name)


def test_student_experience_and_years_requirement():
    assert _part(STUDENT, JD, "experience_relevance") == 60
    assert _part(STUDENT, JD + "\n3+ years of experience", "experience_relevance") == 20


def test_adding_experience_never_lowers_score():
    assert score_resume(STUDENT + JOB, JD)["ats_score"] >= score_resume(STUDENT, JD)["ats_score"]


def test_missing_mandatory_skills_scores_lower():
    assert score_resume(STUDENT, JD)["ats_score"] > score_resume(STUDENT, "Requirements:\n- Rust\n- Kafka")["ats_score"]


def test_blocked_key_survives_a_flood():
    limiter = SlidingWindowLimiter(max_keys=3)
    limiter.hit("victim", 1, 60)
    for i in range(20):
        limiter.hit(f"k{i}", 5, 60)
    assert limiter.hit("victim", 1, 60) > 0 and len(limiter._data) <= 3


def test_forwarded_header_ignored_by_default():
    assert client_ip(_request("1.2.3.4")) == "9.9.9.9"


def test_docx_expansion_and_oversized_upload(client):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("big.xml", b"0" * (51 * 1024 * 1024))
    for name, body in (("a.docx", buffer.getvalue()), ("a.pdf", b"%PDF-" + b"0" * (11 * 1024 * 1024))):
        assert client.post("/upload_resume", files={"file": (name, body)}).status_code == 413


@pytest.mark.parametrize("text,skill", [
    ("Used React to build a dashboard", "react"),
    ("Used Go to build services", "go"),
    ("Used Excel in my internship", "excel"),
    ("Strong Python, degree is not required", "python"),
])
def test_ordinary_resume_phrasing_keeps_the_skill(text, skill):
    assert skill in extract_skills(text)


def test_late_project_evidence_is_not_hidden_by_earlier_mentions():
    text = "Summary\nDocker\nSkills\nDocker\nCertifications\nDocker\nProjects\n- Deployed the service with Docker for 40 users"
    assert skill_evidence(text, "docker")[0]["strength"] == "strong"


def test_error_responses_keep_cors_headers(client):
    response = client.post(
        "/upload_resume",
        files={"file": ("a.pdf", b"0" * (11 * 1024 * 1024))},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def _request(*forwarded):
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded]
    return Request({"type": "http", "headers": headers, "client": ("9.9.9.9", 1)})


@pytest.mark.parametrize("headers,expected", [
    (("6.6.6.6, 1.2.3.4",), "1.2.3.4"),
    (("6.6.6.6", "1.2.3.4"), "1.2.3.4"),  # proxy added a second header line
    (("not-an-ip",), "9.9.9.9"),
    ((), "9.9.9.9"),
])
def test_trusted_proxy_entry(monkeypatch, headers, expected):
    monkeypatch.setattr(get_settings(), "trusted_proxy_hops", 1)
    monkeypatch.setattr(get_settings(), "trusted_proxies", "9.9.9.0/24")
    assert client_ip(_request(*headers)) == expected


def test_chunked_upload_without_length_is_capped(client):
    def chunks():
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
        for _ in range(11):
            yield b"0" * (1024 * 1024)

    response = client.post("/upload_resume", content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert response.status_code == 413


def test_rejected_attempt_uses_no_quota_and_creates_no_keys():
    limiter = SlidingWindowLimiter()
    limiter.hit("ip", 1, 60)
    retry, _ = limiter.hit_all([("ip", 1, 60), ("email", 5, 60)])
    assert retry > 0 and "email" not in limiter._data


def test_refund_returns_its_own_attempt():
    ticks = iter([1.0, 2.0])
    limiter = SlidingWindowLimiter(clock=lambda: next(ticks))
    _, first = limiter.hit_all([("k", 5, 60)])
    limiter.hit_all([("k", 5, 60)])
    limiter.refund("k", first)
    assert [when for when, _ in limiter._data["k"][1]] == [2.0]


def test_parallel_attempts_cannot_exceed_limit_or_capacity():
    limiter = SlidingWindowLimiter(max_keys=50)
    with ThreadPoolExecutor(16) as pool:
        same = list(pool.map(lambda _: limiter.hit("same", 10, 60), range(200)))
        list(pool.map(lambda i: limiter.hit_all([(f"a{i}", 5, 60), (f"b{i}", 5, 60)]), range(200)))
    assert same.count(0) == 10 and len(limiter._data) <= 50


def test_study_dates_and_zero_year_roles():
    study = "Skills\nPython\nEducation\nB.Tech CSE, 2024 - 2028"
    assert _part(study, JD + "\n2+ years of experience", "experience_relevance") == 20
    assert _part(study, JD + "\n0-2 years of experience", "experience_relevance") == 60


def test_unrelated_experience_scores_below_relevant_experience():
    chef = "Experience\nChef, Hotel, 2019 - 2025\n- Managed a kitchen team of 10"
    assert _part(chef, JD, "experience_relevance") == 60
    assert _part(chef, JD, "project_relevance") == 30
    assert _part(chef, JD + "\n2+ years of experience", "experience_relevance") == 60
    assert _part(STUDENT + JOB, JD, "experience_relevance") == 100


def test_dated_years_are_counted_in_full():
    jd = JD + "\n5+ years of experience"
    for span in ("2019 - 2025", "2019 - Present"):
        assert _part(f"Experience\nDeveloper, Acme, {span}\n- Developed Python services", jd, "experience_relevance") == 100
    recent = "Experience\nDeveloper, Acme, 2025 - Present\n- Developed Python services"
    assert _part(recent, jd, "experience_relevance") == 45


@pytest.mark.parametrize("allowlist", ["", "10.0.0.0/8"])
def test_header_ignored_unless_peer_is_allowlisted(monkeypatch, allowlist):
    monkeypatch.setattr(get_settings(), "trusted_proxy_hops", 1)
    monkeypatch.setattr(get_settings(), "trusted_proxies", allowlist)
    assert client_ip(_request("1.2.3.4")) == "9.9.9.9"


def test_full_table_keeps_unblocked_history_and_recovers_after_expiry():
    now = [0.0]
    limiter = SlidingWindowLimiter(max_keys=2, clock=lambda: now[0])
    limiter.hit("ip", 3, 60)
    limiter.hit("email", 3, 60)
    assert all(limiter.hit(f"new{i}", 3, 60) for i in range(10))
    assert set(limiter._data) == {"ip", "email"}
    assert limiter.hit("ip", 3, 60) == 0  # existing keys still work
    now[0] = 61
    assert limiter.hit("new", 3, 60) == 0


def test_parallel_refunds_only_remove_their_own_attempt():
    limiter = SlidingWindowLimiter(clock=lambda: 1.0)  # identical timestamps
    with ThreadPoolExecutor(16) as pool:
        ids = [a for _, a in pool.map(lambda _: limiter.hit_all([("k", 100, 60)]), range(50))]
        list(pool.map(lambda a: limiter.refund("k", a), ids[:20] * 2))
    assert {a for _, a in limiter._data["k"][1]} == set(ids[20:])


def test_invented_paths_share_one_bucket(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_rate_limit", True)
    for i in range(5):
        client.get(f"/nope/{i}")
    assert sum(key.endswith(":unmatched") for key in RateLimitMiddleware.limiter._data) == 1
    assert len(RateLimitMiddleware.limiter._data) == 1


def test_upload_body_is_streamed_not_buffered():
    events = []

    async def app(scope, receive, send):
        while (await receive()).get("more_body"):
            events.append("consumed")

    async def receive():
        events.append("sent")
        return {"type": "http.request", "body": b"x", "more_body": events.count("sent") < 3}

    scope = {"type": "http", "path": "/upload_resume", "headers": []}
    asyncio.run(UploadLimitMiddleware(app)(scope, receive, None))
    assert events == ["sent", "consumed", "sent", "consumed", "sent"]


@pytest.mark.parametrize("resume,years,expected", [
    ("Skills\nPython", "", 60),  # fresher, no minimum stated
    ("Skills\nPython", "0-2", 60),
    ("Skills\nPython", "3+", 20),  # a stated minimum still applies
    (STUDENT + JOB, "0-2", 80),
    ("Experience\nDeveloper, Acme, 2019 - 2025\n- Developed Python services for 100 users", "3+", 100),
])
def test_entry_level_and_experienced_candidates(resume, years, expected):
    jd = JD + (f"\n{years} years of experience" if years else "")
    score = _part(resume, jd, "experience_relevance")
    assert score >= expected if expected == 80 else score == expected


@pytest.mark.parametrize("path,key", [
    ("/auth/login", "/auth/login"),
    ("/analyze", "/analyze"),
    ("/ats_score", "/ats_score"),
    ("/resumes/abc", "/resumes/{resume_id}"),
])
def test_real_routes_keep_their_own_bucket(client, monkeypatch, path, key):
    monkeypatch.setattr(get_settings(), "enable_rate_limit", True)
    client.post(path, json={})
    assert [k.split(":", 1)[1] for k in RateLimitMiddleware.limiter._data] == [key]
