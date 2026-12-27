import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from microviva import __main__
from microviva import service as service_module
from microviva.api import create_app
from microviva.config import Settings
from microviva.service import Service

from .conftest import HELP_DESK, wait


def start(client, brief, **body):
    r = client.post(f"/api/briefs/{brief}/rehearsals", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def say(client, id, turn, round_, text):
    return client.post(
        f"/api/rehearsals/{id}/answer", json={"turn": turn, "round": round_, "text": text}
    )


GOOD = "It went from 9.4 to 5.8 hours. I will check who worked out the 62%."


# ---------------------------------------------------------------------------- preparing


def test_claims_come_back_checked_with_real_evidence(upload):
    b = upload()
    assert b["status"] == "ready", b["stage"]
    by_text = {c["text"]: c for c in b["claims"]}
    # The claim that is not in the document was dropped.
    assert list(by_text) == [
        "It cut the average first reply time by 62%.",
        "fell from 18% to 11%.",
        "Complaints did not go up at any point during the pilot.",
    ]
    wrong, fine, invented = by_text.values()
    assert wrong["verdict"] == "conflict"
    assert wrong["evidence"][0]["file"] == "pilot-results.csv"
    assert wrong["evidence"][0]["where"] == "rows 7 to 11"
    assert fine["verdict"] == "backed"
    # The model said "supported" and made up the quote, so it counts for nothing.
    assert (invented["verdict"], invented["evidence"]) == ("absent", [])


def test_a_figure_must_stand_in_the_passage_that_was_cited():
    from microviva.claims import Checked, Quoted, settle
    from microviva.reading import Passage

    shown = [Passage("a", "1", "35 patients had the disease."), Passage("a", "2", "24 did not.")]
    reply = Checked(
        claim=1,
        reason="",
        verdict="supported",
        quotes=[Quoted(passage=1, quote="35 patients had the disease")],
    )
    assert settle("24 patients had the disease.", reply, shown)["verdict"] == "partly"
    assert settle("35 patients had the disease.", reply, shown)["verdict"] == "backed"


def test_without_sources_nothing_is_called_wrong(client, fake):
    text = (HELP_DESK / "proposal.md").read_text()
    r = client.post(
        "/api/briefs", data={"reader": "other", "other_reader": "The mayor", "text": text}
    )
    b = wait(client, r.json()["id"])
    assert {c["verdict"] for c in b["claims"]} == {"unchecked"}
    assert b["reader_name"] == "The mayor"
    assert not any(p.startswith("Check each claim") for p in fake.prompts)
    assert any("The mayor" in p for p in fake.prompts)


def test_a_suggested_answer_loses_figures_that_are_in_no_file(client, upload):
    id = start(client, upload()["id"], count=1)
    turn = say(client, id, 0, 1, None).json()["turn"]
    assert turn["answer"] == "It went from 9.4 to 5.8 hours. I will check."


def test_the_document_is_not_proof_of_its_own_claim(client, fake, upload):
    own = "It cut the average first reply time by 62%."
    fake.replies["prepare"] = {
        "prepared": [
            {
                "question": 1,
                "points": [{"text": "The pilot cut it by 62%", "passage": 0, "quote": own}],
                "answer": "The pilot cut the average first reply time by 62%.",
            }
        ]
    }
    id = start(client, upload()["id"], count=1)
    turn = say(client, id, 0, 1, None).json()["turn"]
    assert turn["points"] == [
        {"text": f"Show where this comes from: {own}", "evidence": None, "said": "missed"}
    ]
    assert turn["answer"].startswith("I cannot show you that yet.")


def test_a_source_that_agrees_with_a_shaky_claim_still_counts():
    from microviva.questions import _circular

    claim = {"text": "Costs fell by 12%.", "verdict": "partly"}
    point = {
        "text": "Costs fell by 12%",
        "evidence": {"file": "a.csv", "quote": "Costs fell by 12%."},
    }
    assert not _circular(point, claim, document="report.docx")
    assert _circular(point, claim, document="a.csv")


@pytest.mark.parametrize(
    ("files", "data", "status", "says"),
    [
        ([], {"reader": "manager"}, 422, "Add the document"),
        ([("document", ("a.md", b"Too short."))], {"reader": "manager"}, 422, "too short"),
        ([("document", ("a.exe", b"x" * 900))], {"reader": "manager"}, 422, "not supported"),
        ([("document", ("a.md", b"words " * 90))], {"reader": "other"}, 422, "who will be asking"),
        ([("document", ("a.md", b"words " * 90))], {"reader": "nobody"}, 422, "who will be asking"),
        ([("document", ("a.md", b"words " * 90))], {}, 422, "reader"),
    ],
)
def test_a_bad_upload_is_explained(client, files, data, status, says):
    r = client.post("/api/briefs", files=files or None, data=data)
    assert r.status_code == status
    assert says in r.json()["detail"]


def test_too_much_is_refused(settings, model):
    s = replace(settings, max_document_chars=1000, max_files=1, max_file_mb=1)
    with TestClient(create_app(s, Service(s, model=model))) as c:

        def post(size, extra=0):
            files = [("document", ("a.md", b"words here. " * size))]
            files += [("sources", (f"{i}.md", b"Some words.")) for i in range(extra)]
            return c.post("/api/briefs", files=files, data={"reader": "manager"}).json()["detail"]

        assert "too long" in post(200)
        assert "at most 1 files" in post(50, extra=2)
        assert "over 1 MB" in post(100_000)
        assert "too much" in post(400_000)
        unsized = c.post("/api/briefs", content=iter([b"x"]))
        assert unsized.status_code == 413


def test_a_failure_is_shown_and_can_be_tried_again(client, fake, upload):
    fake.replies["ask"] = httpx.Response(401)
    b = upload()
    assert b["status"] == "failed"
    assert "refused this server's key" in b["stage"]
    fake.replies.clear()
    assert client.post(f"/api/briefs/{b['id']}/retry").status_code == 202
    assert wait(client, b["id"])["status"] == "ready"


def test_work_lost_in_a_restart_is_marked_as_failed(service, settings, model):
    service.store.add_brief(
        id="x", now=1, about={"reader": "manager"}, passages=([], []), stage="Reading"
    )
    again = Service(settings, model=model)
    assert again.store.brief("x")["status"] == "failed"
    again.close()


# --------------------------------------------------------------------------- practising


def test_a_whole_rehearsal(client, upload):
    b = upload()
    id = start(client, b["id"], count=2)
    r = client.get(f"/api/rehearsals/{id}").json()
    assert (r["total"], r["at"], r["done"]) == (2, 0, False)
    assert r["question"]["ask"] == "Where does the 62% figure come from?"

    vague = say(client, id, 0, 1, "It is just a very good tool, everybody says so.").json()
    assert (vague["closed"], vague["follow_up"]) == (False, "Which weeks are you comparing?")
    r = client.get(f"/api/rehearsals/{id}").json()
    assert (r["question"]["round"], r["question"]["ask"]) == (2, "Which weeks are you comparing?")

    better = say(client, id, 0, 2, GOOD).json()
    assert better["turn"]["result"] == "strong"
    assert [p["said"] for p in better["turn"]["points"]] == ["covered", "owned"]
    assert better["turn"]["points"][0]["evidence"]["file"] == "pilot-results.csv"

    last = say(client, id, 1, 1, None).json()
    assert (last["closed"], last["done"], last["turn"]["result"]) == (True, True, "stuck")

    s = client.get(f"/api/rehearsals/{id}/sheet").json()
    assert s["tally"] == {"strong": 1, "shaky": 0, "stuck": 1}
    assert len(s["turns"]) == 2
    assert len(s["unasked"]) == b["questions"] - 2
    assert client.get(f"/api/briefs/{b['id']}").json()["rehearsals"][0]["done"]


def test_the_answers_stay_hidden_until_the_question_is_over(client, upload):
    id = start(client, upload()["id"], count=1)
    assert "9.4" not in client.get(f"/api/rehearsals/{id}").text
    assert "9.4" not in say(client, id, 0, 1, "Not sure what to say about that one.").text


def test_an_answer_counts_once(client, upload):
    id = start(client, upload()["id"], count=2)
    assert say(client, id, 0, 1, GOOD).status_code == 200
    assert say(client, id, 0, 1, GOOD).status_code == 409
    assert say(client, id, 1, 2, GOOD).status_code == 409


def test_credit_needs_the_persons_own_words(client, fake, upload):
    fake.replies["judge"] = {
        "points": [
            {"point": 1, "said": "covered", "quote": "we compared the same eight weeks"},
            {"point": 9, "said": "covered", "quote": "no such point"},
        ],
        "mistakes": [{"quote": "never said this", "passage": 1, "source": "nor this", "why": "?"}],
        "comment": "",
        "follow_up": "",
    }
    id = start(client, upload()["id"], count=1)
    say(client, id, 0, 1, "I am confident that this tool is a good idea for everyone.")
    turn = say(client, id, 0, 2, "As I said, I am confident that it is a good idea.").json()["turn"]
    assert [p["said"] for p in turn["points"]] == ["hinted", "missed"]
    assert all(not r["mistakes"] for r in turn["rounds"])


def test_a_real_mistake_is_shown_with_its_proof(client, fake, upload):
    fake.replies["judge"] = {
        "points": [{"point": 1, "said": "covered", "quote": "we saved 75 hours a week"}],
        "mistakes": [
            {
                "quote": "we saved 75 hours a week",
                "passage": 1,
                "source": "Agent hours saved: 58",
                "why": "The average was 58.",
            }
        ],
        "comment": "",
        "follow_up": "",
    }
    id = start(client, upload()["id"], count=1)
    say(client, id, 0, 1, "On average we saved 75 hours a week in the pilot.")
    turn = say(client, id, 0, 2, "On average we saved 75 hours a week in the pilot.").json()["turn"]
    assert turn["rounds"][0]["mistakes"][0]["evidence"]["quote"] == "Agent hours saved: 58"


def test_correcting_the_document_is_not_a_mistake(client, fake, upload):
    right = "The real cut was 38%, from 9.4 hours to 5.8."
    fake.replies["judge"] = {
        "points": [{"point": 1, "said": "covered", "quote": right}],
        "mistakes": [
            {
                "quote": "The real cut was 38%",
                "passage": 1,
                "source": "It cut the average first reply time by 62%.",
                "why": "The document says 62%.",
            }
        ],
        "comment": "",
        "follow_up": "",
    }
    id = start(client, upload()["id"], count=1)
    say(client, id, 0, 1, right)
    turn = say(client, id, 0, 2, right).json()["turn"]
    assert all(not r["mistakes"] for r in turn["rounds"])


def test_words_that_make_a_key_point_are_not_also_a_mistake(client, fake, upload):
    right = "The real cut was 38%, from 9.4 hours to 5.8."
    clash = {
        "quote": "The real cut was 38%",
        "passage": 1,
        "source": "Average first reply (hours): 5.8",
        "why": "It is an average.",
    }
    wrong = {**clash, "quote": "We tested every queue"}
    fake.replies["judge"] = {
        "points": [{"point": 1, "said": "covered", "quote": right}],
        "mistakes": [clash, wrong],
        "comment": "",
        "follow_up": "",
    }
    id = start(client, upload()["id"], count=1)
    say(client, id, 0, 1, f"{right} We tested every queue.")
    turn = say(client, id, 0, 2, "I do not know.").json()["turn"]
    assert [m["said"] for m in turn["rounds"][0]["mistakes"]] == ["We tested every queue."]


def test_weak_questions_can_be_practised_alone(client, upload):
    b = upload()["id"]
    id = start(client, b, only=[2, 2, 99])
    assert client.get(f"/api/rehearsals/{id}").json()["total"] == 1
    assert client.post(f"/api/briefs/{b}/rehearsals", json={"only": [99]}).status_code == 404


# ------------------------------------------------------------------- keeping and limits


def test_deleting_takes_the_practice_with_it(client, upload):
    b = upload()["id"]
    id = start(client, b, count=1)
    assert client.delete(f"/api/briefs/{b}").status_code == 204
    assert client.get(f"/api/briefs/{b}").status_code == 404
    assert client.get(f"/api/rehearsals/{id}").status_code == 404


def test_documents_expire(client, upload, service, clock):
    b = upload()["id"]
    clock.t += 6 * 86_400
    service.purge()
    assert client.get(f"/api/briefs/{b}").status_code == 200
    clock.t += 2 * 86_400
    assert service.purge() == 1
    assert client.get(f"/api/briefs/{b}").status_code == 404


def test_the_daily_limit_covers_everyone(settings, model, clock):
    s = replace(settings, documents_per_day=1)
    svc = Service(s, model=model, clock=clock)
    with TestClient(create_app(s, svc)) as c:
        data = {"reader": "manager", "text": "A sentence with words in it. " * 20}
        assert c.post("/api/briefs", data=data).status_code == 201
        assert "limit for today" in c.post("/api/briefs", data=data).json()["detail"]
        clock.t += 86_400
        assert c.post("/api/briefs", data=data).status_code == 201


def test_one_visitor_cannot_use_it_all(settings, service):
    s = replace(settings, documents_per_hour=1)
    service.settings = s
    with TestClient(create_app(s, service)) as c:
        data = {"reader": "manager", "text": "A sentence with words in it. " * 20}
        assert [c.post("/api/briefs", data=data).status_code for _ in range(2)] == [201, 429]


def test_pages_are_protected(client):
    r = client.get("/api/about")
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "microphone=(self)" in r.headers["permissions-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert client.head("/api/health").status_code == 200
    assert client.get("/api/nothing").status_code == 404


def test_the_web_app_is_served_and_nothing_outside_it(settings, service, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>app</p>")
    (tmp_path / "secret.txt").write_text("secret")
    s = replace(settings, web_dist=dist)
    with TestClient(create_app(s, service)) as c:
        assert c.get("/d/anything").text == "<p>app</p>"
        assert c.get("/d/anything").headers["x-robots-tag"] == "noindex"
        assert "secret" not in c.get("/%2e%2e/secret.txt").text


# ------------------------------------------------------------- the example and no model


def test_the_example_works_without_a_model(settings):
    s = replace(settings, model_url="", model="", model_key="")
    with TestClient(create_app(s, Service(s))) as c:
        assert c.get("/api/about").json()["model"] is None
        b = c.get("/api/briefs/example").json()
        assert (b["status"], b["example"]) == ("ready", True)
        sheet = c.get("/api/rehearsals/example/sheet").json()
        assert sheet["done"]
        assert sheet["turns"]
        r = c.post("/api/briefs", data={"reader": "manager", "text": "Words. " * 100})
        assert r.status_code == 503
        assert c.post("/api/briefs/example/rehearsals", json={}).status_code == 503
        c.delete("/api/briefs/example")
        assert c.get("/api/briefs/example").status_code == 200


def test_the_example_is_true_to_its_files():
    """Every quote in it must really be in the files under examples/, and every verdict must be
    one the rules would allow."""
    from microviva import rules
    from microviva.reading import read
    from microviva.text import locate

    from .conftest import SOURCES

    e = json.loads(service_module.EXAMPLE.read_text(encoding="utf-8"))
    doc = [p.to_dict() for p in read("proposal.md", (HELP_DESK / "proposal.md").read_bytes())]
    src = [p.to_dict() for n in SOURCES for p in read(n, (HELP_DESK / n).read_bytes())]
    assert e["passages"] == [doc, src]
    places = [service_module.Passage(**p) for p in doc + src]
    quotes = [x for c in e["result"]["claims"] for x in c["evidence"]]
    quotes += [
        p["evidence"] for q in e["result"]["questions"] for p in q["points"] if p["evidence"]
    ]
    for x in quotes:
        inside = [p for p in places if (p.file, p.where) == (x["file"], x["where"])]
        assert locate(x["quote"], inside), x
    for c in e["result"]["claims"]:
        assert locate(c["text"], places[: len(doc)])
        assert (c["verdict"] == rules.ABSENT) == (not c["evidence"])
    for t in e["rehearsal"]["turns"]:
        q = e["result"]["questions"][t["question"]]
        states = rules.best_of([r["points"] for r in t["rounds"]], len(q["points"]))
        wrong = len(t["rounds"][-1]["mistakes"])
        assert t["points"] == states
        evidence = [p["evidence"] is not None for p in q["points"]]
        assert t["result"] == rules.outcome(states, evidence, wrong)


# ------------------------------------------------------------------------ command line


def test_check_prints_claims_and_questions(monkeypatch, capsys, model):
    monkeypatch.setattr(__main__, "Model", lambda _: model)
    args = ["check", str(HELP_DESK / "proposal.md"), "--source", str(HELP_DESK)]
    assert __main__.main(args) == 0
    out = capsys.readouterr().out
    assert "YOUR FILES SAY OTHERWISE" in out
    assert "Average first reply (hours): 5.8" in out
    assert "1. Where does the 62% figure come from?" in out
    assert __main__.main([*args, "--strict"]) == 1


def test_check_explains_what_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(__main__, "Settings", lambda: Settings(model_url="", model=""))
    assert __main__.main(["check", str(HELP_DESK / "proposal.md")]) == 2
    assert "No AI model" in capsys.readouterr().err
