from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from microviva.api import create_app
from microviva.config import Settings
from microviva.model import Model
from microviva.service import Service

ROOT = Path(__file__).resolve().parents[1]
HELP_DESK = ROOT / "examples" / "help-desk"
SOURCES = ["pilot-results.csv", "customer-survey.md", "supplier-quote.md"]


class FakeModel:
    """Stands in for the model endpoint. Replies are chosen by what the prompt asks for."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.replies: dict[str, object] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["messages"][1]["content"]
        self.prompts.append(prompt)
        if "\nRead this document." in prompt:
            kind = "read"
        elif prompt.startswith("Check each claim"):
            kind = "check"
        elif "\nThe reader is" in prompt:
            kind = "ask"
        elif prompt.startswith("Someone will be asked"):
            kind = "prepare"
        else:
            kind = "judge"
        reply = self.replies.get(kind) or getattr(self, kind)(prompt)
        if isinstance(reply, httpx.Response):
            return reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def read(self, _: str) -> dict:
        return {
            "about": "A proposal to roll out AutoReply.",
            "claims": [
                {"quote": "It cut the average first reply time by 62%.", "weight": 3},
                {"quote": "fell from 18% to 11%", "weight": 2},
                {"quote": "Nobody has ever left the company.", "weight": 3},  # not in the text
                {"quote": "Complaints did not go up at any point during the pilot.", "weight": 1},
            ],
        }

    def check(self, prompt: str) -> dict:
        out = []
        for n, claim in re.findall(r"^Claim (\d+): (.+)$", prompt, re.M):
            if "62%" in claim:
                got = ("contradicted", ["Average first reply (hours): 5.8"])
            elif "18%" in claim:
                got = ("supported", ["Passed to second agent: 18%", "Passed to second agent: 11%"])
            else:
                got = ("supported", ["Complaints fell every single week."])  # invented
            out.append(
                {
                    "claim": int(n),
                    "reason": "A reason.",
                    "verdict": got[0],
                    "quotes": [{"passage": 1, "quote": q} for q in got[1]],
                }
            )
        return {"checks": out}

    def ask(self, _: str) -> dict:
        topics = [
            ("Where does the 62% figure come from?", "evidence", 1),
            ("Why would the technical queue behave like billing?", "assumption", 0),
            ("Who carries the cost of cancelling early?", "cost", 0),
            ("How did you count complaints during the pilot?", "method", 3),
        ]
        return {
            "gaps": ["No cost for training"],
            "questions": [
                {"question": q, "angle": a, "claim": c, "why": "It matters.", "hard": 2}
                for q, a, c in topics
            ],
        }

    def prepare(self, prompt: str) -> dict:
        return {
            "prepared": [
                {
                    "question": int(n),
                    "points": [
                        {
                            "text": "The files give 9.4 and 5.8 hours",
                            "passage": 1,
                            "quote": "Average first reply (hours): 5.8",
                        },
                        {"text": "Say who worked out the figure", "passage": 0, "quote": ""},
                    ],
                    "answer": "It went from 9.4 to 5.8 hours. That saves £999,000. I will check.",
                }
                for n in re.findall(r"^Question (\d+):", prompt, re.M)
            ]
        }

    def judge(self, prompt: str) -> dict:
        said = re.findall(r'<material name="answer">\n(.*?)\n</material>', prompt, re.S)[-1]
        full = "9.4" in said
        return {
            "points": [
                {"point": 1, "said": "covered" if full else "missed", "quote": said},
                {"point": 2, "said": "owned" if full else "missed", "quote": said},
            ],
            "mistakes": [],
            "comment": "A comment.",
            "follow_up": "Which weeks are you comparing?",
        }


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        db_path=tmp_path / "t.db", model_url="http://model.test/v1", model_key="k", model="m",
        web_dist=tmp_path / "none",
    )  # fmt: skip


@pytest.fixture
def fake() -> FakeModel:
    return FakeModel()


@pytest.fixture
def model(settings, fake) -> Model:
    return Model(settings, httpx.MockTransport(fake), sleep=lambda _: None)


@pytest.fixture
def service(settings, model, clock):
    s = Service(settings, model=model, clock=clock)
    yield s
    s.close()


@pytest.fixture
def client(settings, service):
    with TestClient(create_app(settings, service)) as c:
        yield c


def wait(client: TestClient, id: str) -> dict:
    for _ in range(200):
        b = client.get(f"/api/briefs/{id}").json()
        if b["status"] != "working":
            return b
        time.sleep(0.02)
    raise AssertionError("it never finished")


@pytest.fixture
def upload(client):
    def go(**data) -> dict:
        files = [("document", ("proposal.md", (HELP_DESK / "proposal.md").read_bytes()))]
        files += [("sources", (n, (HELP_DESK / n).read_bytes())) for n in SOURCES]
        r = client.post("/api/briefs", files=files, data={"reader": "manager", **data})
        assert r.status_code == 201, r.text
        return wait(client, r.json()["id"])

    return go
