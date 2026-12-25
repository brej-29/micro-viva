import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from microviva import viva as viva_module
from microviva.api import Limiter, create_app
from microviva.questions import Item


def items(svc, viva_id):
    row = svc.store.viva(viva_id)
    return {i["id"]: Item.from_dict(i) for i in svc.store.items(row["snapshot_id"])}, row["state"]


def start(client, **body):
    sample = client.get("/api/about").json()["sample"]["id"]
    r = client.post("/api/vivas", json={"snapshot_id": sample, **body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def sit(client, svc, id, right=lambda n: True):
    """Answer every question. Returns the state after the last one."""
    while True:
        v = client.post(f"/api/vivas/{id}/next").json()
        if v["status"] != "active":
            return v
        pool, state = items(svc, id)
        item = pool[state["turns"][-1]["item_id"]]
        n = v["question"]["number"]
        choice = item.answer if right(n) else None
        r = client.post(f"/api/vivas/{id}/answer", json={"number": n, "choice": choice})
        assert r.status_code == 200, r.text


def upload(client, data, name="p.zip"):
    return client.post("/api/imports/zip", files={"file": (name, data, "application/zip")})


# ------------------------------------------------------------------------------- practice


def test_a_whole_practice_viva(client, svc):
    id = start(client, questions=10)
    assert sit(client, svc, id)["status"] == "done"
    r = client.get(f"/api/vivas/{id}/report").json()
    assert r["verdict"] == "strong" and r["right"] == r["asked"] <= 10
    assert r["low"] <= r["score"] <= r["high"]
    assert sum(a["asked"] for a in r["areas"]) == r["asked"]


def test_knowing_nothing(client, svc):
    id = start(client)
    sit(client, svc, id, right=lambda n: False)
    assert client.get(f"/api/vivas/{id}/report").json()["verdict"] == "weak"


def test_a_question_never_carries_its_answer(client, svc):
    id = start(client, questions=20)
    for _ in range(12):
        v = client.post(f"/api/vivas/{id}/next").json()
        if v["status"] != "active":
            break
        q = v["question"]
        assert not {"answer", "explanation", "original_line", "difficulty", "guess"} & set(q)
        if q["kind"] in ("where_defined", "who_imports", "who_calls"):
            assert q["path"] is None
        client.post(f"/api/vivas/{id}/answer", json={"number": q["number"], "choice": None})


def test_repeating_a_request_changes_nothing(client, svc):
    id = start(client)
    a = client.post(f"/api/vivas/{id}/next").json()["question"]
    b = client.post(f"/api/vivas/{id}/next").json()["question"]
    assert a == b
    first = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": None}).json()
    pool, state = items(svc, id)
    right = pool[state["turns"][0]["item_id"]].answer
    again = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": right}).json()
    assert first["marked"] == again["marked"] and not again["marked"]["correct"]


def test_answering_ahead_is_refused(client):
    id = start(client)
    r = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": 0})
    assert r.status_code == 409


def test_the_report_waits_for_the_end(client):
    assert client.get(f"/api/vivas/{start(client)}/report").status_code == 409


def test_the_server_keeps_the_time(client, svc, clock):
    id = start(client, seconds=60)
    q = client.post(f"/api/vivas/{id}/next").json()["question"]
    assert q["seconds_left"] == 60
    clock.t += 20
    assert client.get(f"/api/vivas/{id}").json()["question"]["seconds_left"] == 40
    clock.t += 60
    pool, state = items(svc, id)
    right = pool[state["turns"][0]["item_id"]].answer
    m = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": right}).json()["marked"]
    assert m["timed_out"] and not m["correct"]


def test_an_empty_answer_at_the_buzzer_is_out_of_time(client, clock):
    id = start(client, seconds=60)
    client.post(f"/api/vivas/{id}/next")
    clock.t += 60.1  # what the page sends when its own clock reaches zero
    m = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": None}).json()["marked"]
    assert m["timed_out"]


def test_many_people_at_once(client, svc):
    """The version this replaced returned 500s and lost sessions under exactly this load."""

    def one(_):
        id = start(client)
        with ThreadPoolExecutor(3) as p:
            codes = [
                r.status_code
                for r in p.map(lambda _: client.post(f"/api/vivas/{id}/next"), range(3))
            ]
            codes += [
                r.status_code
                for r in p.map(
                    lambda _: client.post(
                        f"/api/vivas/{id}/answer", json={"number": 1, "choice": None}
                    ),
                    range(3),
                )
            ]
        assert len(svc.store.viva(id)["state"]["turns"]) == 1
        return codes

    with ThreadPoolExecutor(12) as p:
        seen = Counter(c for codes in p.map(one, range(36)) for c in codes)
    assert seen == {200: 216}


# -------------------------------------------------------------------------------- imports


def test_import_a_zip(client, svc, project_zip):
    s = upload(client, project_zip, "my-app.zip").json()
    assert s["label"] == "my-app" and s["profile"]["questions"] > 50
    assert "items" not in s
    r = client.post("/api/vivas", json={"snapshot_id": s["id"]})
    assert r.status_code == 201


def test_importing_twice_gives_different_questions(client, svc, project_zip):
    a, b = (upload(client, project_zip).json()["id"] for _ in range(2))
    assert svc.store.items(a) != svc.store.items(b)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/imports/github", {"url": "http://localhost:8000/admin"}),
        ("/api/vivas", {"snapshot_id": "x", "questions": 500}),
        ("/api/exams", {"title": "   "}),
    ],
)
def test_bad_requests_say_what_is_wrong(client, path, body):
    r = client.post(path, json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_uploads_are_capped(client, svc, monkeypatch):
    monkeypatch.setattr(type(svc.settings), "max_archive_mb", 0, raising=False)
    object.__setattr__(svc.settings, "max_archive_mb", 0)
    assert upload(client, b"x" * 10).status_code == 422


def test_imports_are_rate_limited(svc):
    object.__setattr__(svc.settings, "imports_per_hour", 2)
    c = TestClient(create_app(svc=svc))
    codes = [c.post("/api/imports/github", json={"url": "nope"}).status_code for _ in range(3)]
    assert codes == [422, 422, 429]


def test_limiter_forgets():
    t = [0.0]
    limiter = Limiter(clock=lambda: t[0])
    assert [limiter.allow("a", "x", 1), limiter.allow("a", "x", 1)] == [True, False]
    assert limiter.allow("b", "x", 1)
    t[0] = 3601
    assert limiter.allow("a", "x", 1)


# ---------------------------------------------------------------------------------- exams


def make_exam(client, **body):
    r = client.post("/api/exams", json={"title": "Coursework 2", **body})
    assert r.status_code == 201, r.text
    return r.json()["code"], {"X-Exam-Key": r.json()["key"]}


def test_a_whole_exam(client, svc, project_zip):
    code, key = make_exam(client, questions=6, seconds=0)
    info = client.get(f"/api/exams/{code.lower()}").json()
    assert info["title"] == "Coursework 2" and "key_hash" not in json.dumps(info)

    snap = upload(client, project_zip).json()["id"]
    id = client.post(f"/api/exams/{code}/join", json={"name": " Ada ", "snapshot_id": snap}).json()[
        "id"
    ]
    v = client.post(f"/api/vivas/{id}/next").json()
    v = client.post(f"/api/vivas/{id}/answer", json={"number": 1, "choice": None}).json()
    assert v["marked"] is None, "an exam must not mark answers as it goes"
    v = sit(client, svc, id)
    assert v["status"] == "written" and v["written"]["before"] != v["written"]["after"]
    done = client.post(f"/api/vivas/{id}/written", json={"text": "It breaks `made_up_name`."})
    assert done.json()["status"] == "done"
    assert client.get(f"/api/vivas/{id}/report").status_code == 403

    results = client.get(f"/api/exams/{code}/results", headers=key).json()
    assert [(r["candidate"], r["status"]) for r in results["vivas"]] == [("Ada", "done")]
    report = client.get(f"/api/exams/{code}/results/{id}", headers=key).json()
    assert report["written"]["missing"] == ["made_up_name"]
    assert report["written"]["feedback"] is None


def test_results_need_the_key(client):
    code, key = make_exam(client)
    for headers in ({"X-Exam-Key": "wrong"}, {"X-Exam-Key": ""}):
        assert client.get(f"/api/exams/{code}/results", headers=headers).status_code == 403
        assert client.delete(f"/api/exams/{code}", headers=headers).status_code == 403
    assert client.get(f"/api/exams/{code}/results").status_code == 422
    assert client.get("/api/exams/NOPE/results", headers=key).status_code == 403


def test_one_exam_cannot_read_another(client, svc, project_zip):
    code, _ = make_exam(client)
    _, other = make_exam(client)
    other_code, _ = make_exam(client)
    snap = upload(client, project_zip).json()["id"]
    id = client.post(f"/api/exams/{code}/join", json={"name": "A", "snapshot_id": snap}).json()[
        "id"
    ]
    assert client.get(f"/api/exams/{other_code}/results/{id}", headers=other).status_code == 403


def test_nobody_can_practise_on_exam_questions(client, project_zip):
    code, _ = make_exam(client)
    snap = upload(client, project_zip).json()["id"]
    assert client.post("/api/vivas", json={"snapshot_id": snap}).status_code == 201
    r = client.post(f"/api/exams/{code}/join", json={"name": "A", "snapshot_id": snap})
    assert r.status_code == 403, "already practised on"

    fresh = upload(client, project_zip).json()["id"]
    ok = client.post(f"/api/exams/{code}/join", json={"name": "A", "snapshot_id": fresh})
    assert ok.status_code == 201
    assert client.post("/api/vivas", json={"snapshot_id": fresh}).status_code == 403


def test_an_exam_on_a_fixed_project(client, project_zip):
    snap = upload(client, project_zip, "shared.zip").json()["id"]
    code, _ = make_exam(client, snapshot_id=snap)
    info = client.get(f"/api/exams/{code}").json()
    assert info["project"] == "shared" and snap not in json.dumps(info)
    for name in ("A", "B"):
        assert client.post(f"/api/exams/{code}/join", json={"name": name}).status_code == 201


def test_deleting(client, svc, project_zip):
    snap = upload(client, project_zip).json()["id"]
    id = client.post("/api/vivas", json={"snapshot_id": snap}).json()["id"]
    assert client.delete(f"/api/vivas/{id}").status_code == 204
    assert client.get(f"/api/vivas/{id}").status_code == 404
    assert client.get(f"/api/snapshots/{snap}").status_code == 404, "the code goes too"

    code, key = make_exam(client)
    snap = upload(client, project_zip).json()["id"]
    id = client.post(f"/api/exams/{code}/join", json={"name": "A", "snapshot_id": snap}).json()[
        "id"
    ]
    assert client.delete(f"/api/vivas/{id}").status_code == 403, "candidates cannot erase a result"
    assert client.delete(f"/api/exams/{code}", headers=key).status_code == 204
    assert client.get(f"/api/vivas/{id}").status_code == 404
    assert client.get(f"/api/snapshots/{snap}").status_code == 404


def test_old_records_are_purged(client, svc, clock, project_zip):
    snap = upload(client, project_zip).json()["id"]
    code, _ = make_exam(client)
    old = client.post("/api/vivas", json={"snapshot_id": snap}).json()["id"]
    clock.t += 31 * 86_400
    new = start(client)
    svc.purge()
    assert svc.store.viva(old) is None and svc.store.snapshot(snap) is None
    assert svc.store.exam(code) is None
    assert svc.store.viva(new) and svc.store.snapshot(svc.sample_id)


# ------------------------------------------------------------------------------------ web


def test_serves_the_web_app(client):
    assert client.get("/").text == "<html>app</html>"
    assert client.get("/viva/abc").text == "<html>app</html>"
    assert "immutable" in client.get("/assets/a.js").headers["cache-control"]
    assert client.get("/api/nope").status_code == 404
    assert "secret" not in client.get("/%2e%2e/secret.txt").text
    assert "secret" not in client.get("/..%2fsecret.txt").text


def test_security_headers(client):
    h = client.get("/api/health").headers
    assert h["referrer-policy"] == "no-referrer" and h["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in h["content-security-policy"]


def test_public_item_covers_every_kind(pool):
    v = viva_module.Viva(seed=1)
    turn = viva_module.Turn("x", 0.0)
    for item in pool:
        view = viva_module.public_item(item, 1, turn, v, 0.0)
        assert item.explanation not in json.dumps(view, ensure_ascii=False)
