"""Deciding on proposals: what a verdict changes, and what it records."""


def make_items(client, n=2):
    ids = []
    for i in range(n):
        ids.append(client.post("/api/knowledge", data={
            "title": "事件 {}".format(i), "content": "内容 {}".format(i), "type": "text",
        }).json()["id"])
    return ids


def make_proposal(client, ids):
    key = "about:logic-" + "-".join(str(i) for i in sorted(ids))
    resp = client.post("/api/knowledge", data={
        "title": "待审 · 疑似同一底层逻辑",
        "content": "模型认为这几条背后是同一个底层逻辑",
        "type": "text",
        "tags": ["kind:proposal", "proposal:logic-group", key],
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_pending_lists_only_open_proposals(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    assert [p["id"] for p in client.get("/api/proposals").json()] == [pid]

    client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})
    assert client.get("/api/proposals").json() == [], "a decided proposal leaves the queue"


def test_approve_links_the_referenced_items(client):
    ids = make_items(client, 3)
    pid = make_proposal(client, ids)

    body = client.post("/api/proposals/{}/decide".format(pid),
                       json={"verdict": "approve", "note": "确实是同一套路"}).json()
    assert sorted(body["linked_items"]) == sorted(ids)

    key = "about:logic-" + "-".join(str(i) for i in sorted(ids))
    for kid in ids:
        assert key in client.get("/api/knowledge/{}".format(kid)).json()["tags"], (
            "approving must make the connection findable on the items themselves")


def test_dismiss_changes_nothing_on_the_items(client):
    ids = make_items(client)
    before = [client.get("/api/knowledge/{}".format(i)).json()["tags"] for i in ids]
    pid = make_proposal(client, ids)

    client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})
    after = [client.get("/api/knowledge/{}".format(i)).json()["tags"] for i in ids]
    assert before == after, "dismissing must not touch the knowledge itself"


def test_decided_proposals_stay_readable_for_spot_checks(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    client.post("/api/proposals/{}/decide".format(pid),
                json={"verdict": "approve", "by": "auto"})

    item = client.get("/api/knowledge/{}".format(pid)).json()
    assert item["id"] == pid, "resolved proposals are retagged, never deleted"
    assert "kind:proposal" not in item["tags"]
    assert "decision:approve" in item["tags"]
    assert "decided-by:auto" in item["tags"], (
        "who decided has to survive, or an automated decision can't be audited")


def test_every_decision_is_recorded_in_the_rubric(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    client.post("/api/proposals/{}/decide".format(pid),
                json={"verdict": "dismiss", "note": "只是顺承因果", "by": "human"})

    log = client.get("/api/proposals/rubric").json()["decisions"]
    assert len(log) == 1
    assert "dismiss" in log[0] and "只是顺承因果" in log[0] and "human" in log[0]


def test_setting_criteria_keeps_the_decision_log(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})

    client.put("/api/proposals/rubric", json={"criteria": "顺承因果不算，跨情境同构才算"})
    body = client.get("/api/proposals/rubric").json()
    assert "跨情境同构" in body["criteria"]
    assert len(body["decisions"]) == 1, (
        "rewriting the derived criteria must never drop the evidence under it")


def test_referenced_items_are_read_live_not_from_the_snapshot(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    client.patch("/api/knowledge/{}".format(ids[0]), json={"content": "改过的正文"})

    items = client.get("/api/proposals/{}/items".format(pid)).json()
    assert [i["id"] for i in items] == sorted(ids)
    assert items[0]["content"] == "改过的正文"


def test_bad_verdict_is_rejected(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    assert client.post("/api/proposals/{}/decide".format(pid),
                       json={"verdict": "maybe"}).status_code == 422


def _decision_count(client):
    return len(client.get("/api/proposals/rubric").json()["decisions"])


def test_deciding_a_non_proposal_is_404_and_changes_nothing(client):
    ids = make_items(client)
    before = client.get("/api/knowledge/{}".format(ids[0])).json()["tags"]
    resp = client.post("/api/proposals/{}/decide".format(ids[0]), json={"verdict": "approve"})
    assert resp.status_code == 404, resp.text
    assert client.get("/api/knowledge/{}".format(ids[0])).json()["tags"] == before, (
        "an ordinary item must not be retagged as a resolved proposal")
    assert _decision_count(client) == 0, "nothing may be written to the decision log"


def test_deciding_a_missing_id_is_404(client):
    assert client.post("/api/proposals/99999/decide", json={"verdict": "dismiss"}).status_code == 404


def test_deciding_twice_is_409_and_not_recorded_again(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    first = client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})
    assert first.status_code == 200, first.text
    tags_after_first = client.get("/api/knowledge/{}".format(pid)).json()["tags"]

    again = client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "approve"})
    assert again.status_code == 409, again.text
    assert _decision_count(client) == 1, "a repeated verdict must not add a second log line"
    assert client.get("/api/knowledge/{}".format(pid)).json()["tags"] == tags_after_first
    for kid in ids:
        assert not any(t.startswith("about:") for t in
                       client.get("/api/knowledge/{}".format(kid)).json()["tags"]), (
            "a refused second verdict must not link the items either")


def _rubric_rows(client):
    import sqlite3

    import app.config as config

    conn = sqlite3.connect(str(config.get_settings().db_path))
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM knowledge_items WHERE (',' || tags || ',') LIKE '%,kind:review-rubric,%'"
        ).fetchone()[0]
    finally:
        conn.close()


def test_reading_the_rubric_never_writes(client):
    total_before = len(client.get("/api/knowledge?limit=100").json())
    body = client.get("/api/proposals/rubric").json()
    assert body == {"item": None, "criteria": "", "decisions": []}
    assert _rubric_rows(client) == 0, "a GET must not create the rubric item"
    assert len(client.get("/api/knowledge?limit=100").json()) == total_before


def test_match_patterns_does_not_create_the_rubric(client, monkeypatch):
    from app.api import llm as llm_api

    seen = {}

    class FakeProvider:
        name = "fake"

        def is_configured(self):
            return True

        def match_patterns(self, patterns, rubric=""):
            seen["rubric"] = rubric
            return []

    monkeypatch.setattr(llm_api, "get_llm_provider", lambda: FakeProvider())
    resp = client.post("/api/llm/match-patterns", json={"patterns": [
        {"id": 1, "pattern": "a"}, {"id": 2, "pattern": "b"}]})
    assert resp.status_code == 200, resp.text
    assert seen["rubric"] == "", "no rubric yet means an empty standard"
    assert _rubric_rows(client) == 0


def test_first_write_creates_the_rubric_once(client):
    ids = make_items(client)
    pid = make_proposal(client, ids)
    client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})
    client.put("/api/proposals/rubric", json={"criteria": "x"})
    assert _rubric_rows(client) == 1
    assert client.get("/api/proposals/rubric").json()["item"]["id"] is not None


def test_failed_decision_rolls_back_the_new_rubric_too(client, monkeypatch):
    # The rubric is created inside the decision's transaction; if recording
    # the decision fails, neither the proposal nor a half-made rubric survives.
    from app.services import review_service

    ids = make_items(client)
    pid = make_proposal(client, ids)

    def boom(*args, **kwargs):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(review_service, "_append_decision", boom)
    import pytest

    with pytest.raises(RuntimeError):
        client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "approve"})
    assert "kind:proposal" in client.get("/api/knowledge/{}".format(pid)).json()["tags"]
    assert _rubric_rows(client) == 0
    for kid in ids:
        assert not any(t.startswith("about:") for t in
                       client.get("/api/knowledge/{}".format(kid)).json()["tags"])


def test_failed_rubric_creation_mid_decision_leaves_proposal_open(client, monkeypatch):
    # get_or_create_rubric used to commit on its own, which committed the
    # proposal's retagging halfway through a decision.
    from app.services import review_service

    ids = make_items(client)
    pid = make_proposal(client, ids)
    real = review_service.get_or_create_rubric

    def create_then_fail(conn):
        real(conn)
        raise RuntimeError("simulated failure after creating the rubric")

    monkeypatch.setattr(review_service, "get_or_create_rubric", create_then_fail)
    import pytest

    with pytest.raises(RuntimeError):
        client.post("/api/proposals/{}/decide".format(pid), json={"verdict": "dismiss"})
    assert "kind:proposal" in client.get("/api/knowledge/{}".format(pid)).json()["tags"]
    assert _rubric_rows(client) == 0
