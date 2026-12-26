"""Atomic persistence for a completed analysis workspace."""

def test_analysis_bundle_creates_linked_records_in_one_request(client, register):
    headers, _ = register()
    payload = {
        "resume": {
            "filename": "bundle-resume.txt",
            "text": "Avery Chen\nSkills\nPython, FastAPI\nExperience\nBuilt APIs.",
            "structured": {"skills": ["python", "fastapi"]},
            "confidence": 85,
            "warnings": [],
        },
        "job": {
            "title": "Backend Engineer",
            "company": "Acme",
            "text": "Build backend services with Python and FastAPI.",
            "structured": {"required_skills": ["python", "fastapi"]},
        },
        "analysis": {
            "role": "Backend Engineer",
            "comparison": {"required_coverage": 100},
            "ats": {"ats_score": 82},
            "suggestions": [],
            "learning_paths": [],
        },
    }

    response = client.post("/analyses/bundle", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    ids = response.json()

    saved_resume = client.get(f"/resumes/{ids['resume_id']}", headers=headers)
    saved_job = client.get(f"/jobs/{ids['job_id']}", headers=headers)
    saved_analysis = client.get(f"/analyses/{ids['analysis_id']}", headers=headers)

    assert saved_resume.status_code == 200
    assert saved_job.status_code == 200
    assert saved_analysis.status_code == 200
    assert saved_analysis.json()["resume_id"] == ids["resume_id"]
    assert saved_analysis.json()["job_id"] == ids["job_id"]
    assert saved_analysis.json()["ats"]["ats_score"] == 82


def test_analysis_bundle_requires_authentication(client):
    response = client.post(
        "/analyses/bundle",
        json={
            "resume": {"text": "A sufficiently long resume body."},
            "job": {"text": "A sufficiently long job description."},
            "analysis": {},
        },
    )
    assert response.status_code == 401


def test_analysis_bundle_validates_all_payloads_before_writing(client, register):
    headers, _ = register()
    response = client.post(
        "/analyses/bundle",
        headers=headers,
        json={
            "resume": {"text": "A sufficiently long resume body."},
            "job": {"text": ""},
            "analysis": {},
        },
    )
    assert response.status_code == 422
    assert client.get("/resumes", headers=headers).json() == []
    assert client.get("/jobs", headers=headers).json() == []
    assert client.get("/analyses", headers=headers).json() == []
