"""POST /applicants/{applicant_id}/check, with the service built on fakes (no Azure)."""

import pytest
from fastapi.testclient import TestClient

from app.applicants.dependencies import get_applicant_service
from app.applicants.service import ApplicantService
from app.main import app
from tests.applicants.test_applicant_service import (
    APPLICANT,
    REPORT,
    FakeFiles,
    FakeModel,
    FakeReader,
    FakeRepository,
)


def client_with(repository: FakeRepository) -> TestClient:
    service = ApplicantService(FakeFiles(), FakeReader(), FakeModel(), repository, 20)
    app.dependency_overrides = {get_applicant_service: lambda: service}
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_overrides():
    yield
    app.dependency_overrides = {}


def post(client: TestClient, types: list[str]):
    body = {"documents": [{"name": REPORT, "types": types}]}
    return client.post(f"/applicants/{APPLICANT}/check", json=body)


def test_a_check_answers_each_rule_with_its_rule_the_values_and_the_missing_documents():
    response = post(client_with(FakeRepository()), ["medical_report"])
    assert response.status_code == 200
    body = response.json()
    assert body["rulebook_version"] == 4
    assert [(r["rule"]["name"], r["status"]) for r in body["results"]] == [
        ("high_bmi", "passed"),
        ("ecg_60_to_64", "not_passed"),
    ]
    assert body["missing_documents"] == ["ecg"]
    bmi = next(value for value in body["values"] if value["parameter"] == "bmi")
    assert bmi["value"] == 37
    assert bmi["sources"][0] == {
        "document": REPORT,
        "page": 1,
        "quote": "Body mass index: 37",
        "checkboxes": [],
    }


def test_an_unknown_document_type_answers_400():
    assert post(client_with(FakeRepository()), ["passport"]).status_code == 400


def test_no_rules_yet_answers_409():
    assert post(client_with(FakeRepository(None)), []).status_code == 409
