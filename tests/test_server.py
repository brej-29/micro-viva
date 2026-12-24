import json

import pytest
from fastapi.testclient import TestClient

from microviva.engine import EngineError
from microviva.exam import Exam
from microviva.server import Sitting, create_app


@pytest.fixture
def client(demo):
    sitting = Sitting("parking", "", lambda progress: Exam(*demo, remember=False, length=3))
    sitting._run()
    return TestClient(create_app(sitting))


def test_a_whole_sitting(client):
    for _ in range(3):
        question = client.get("/api/state").json()["question"]
        assert client.get("/api/report").status_code == 409
        got = client.post("/api/answer", json={"id": question["id"], "choice": None}).json()
        assert got["options"][got["answer"]]["correct"]
        # The same question cannot be answered twice, now that the answer is known.
        again = client.post("/api/answer", json={"id": question["id"], "choice": got["answer"]})
        assert again.status_code == 409
    assert client.get("/api/state").json()["phase"] == "done"
    assert client.get("/api/report").json()["asked"] == 3
    assert client.get("/api/report.md").text.startswith("# micro-viva: parking")


def test_state_does_not_contain_the_answer(client):
    text = json.dumps(client.get("/api/state").json())
    for word in ('"correct"', '"why"', '"answer"', "Confirmed by"):
        assert word not in text


def test_other_websites_cannot_talk_to_it(client):
    question = client.get("/api/state").json()["question"]
    body = {"id": question["id"], "choice": 0}
    assert client.post("/api/answer", json=body,
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/api/answer", json=body,
                       headers={"Origin": "http://testserver"}).status_code == 200


def test_a_problem_is_reported_not_swallowed():
    def fail(progress):
        raise EngineError("no pytest here")
    sitting = Sitting("x", "", fail)
    sitting._run()
    client = TestClient(create_app(sitting))
    assert client.get("/api/state").json()["error"] == "no pytest here"
    assert client.post("/api/finish", json={}).status_code == 409


def test_serves_the_built_interface(client):
    page = client.get("/")
    assert page.status_code == 200 and '<div id="root">' in page.text
