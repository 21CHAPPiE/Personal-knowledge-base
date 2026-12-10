"""scripts/kb_maintenance.py: one run must not send more than --llm-budget
requests to the chat model, which may be a shared service."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "kb_maintenance.py"
OLD_MARK = "2026-01-01T00:00:00Z"
ITEM_TIME = "2026-12-09T00:00:00Z"


@pytest.fixture
def maint(monkeypatch, tmp_path):
    """A fresh copy of the script per test, pointed away from any real
    knowledge base and with every HTTP call answered by a fake."""
    monkeypatch.setenv("KB_BASE_URL", "http://fake.invalid")
    monkeypatch.setenv("KB_API_TOKEN", "")
    spec = importlib.util.spec_from_file_location("kb_maintenance_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    state = tmp_path / "state.json"
    state.write_text(json.dumps({"last_run": OLD_MARK}), encoding="utf-8")
    monkeypatch.setattr(mod, "STATE", str(state))
    monkeypatch.setattr(mod, "gpu_busy", lambda: False)

    mod.calls = []
    mod.items = []
    mod.fail_llm = False

    def fake_api(method, path, json_body=None, fields=None):
        mod.calls.append((method, path))
        if path.startswith("/api/knowledge?"):
            return mod.items if path.endswith("offset=0") else []
        if path == "/api/lessons/reindex":
            return {"embedded": 0}
        if path == "/api/knowledge":
            return {"id": 9999}
        if path.startswith("/api/lessons/match"):
            return []
        if path.startswith("/api/llm/"):
            if mod.fail_llm:
                raise RuntimeError("model down")
            return {}
        raise AssertionError("unexpected call %s %s" % (method, path))

    monkeypatch.setattr(mod, "api", fake_api)
    mod.state_path = state
    return mod


def make_items(n):
    return [{"id": i, "title": "t%d" % i, "content": "x" * 300, "summary": "",
             "tags": [], "updated_at": ITEM_TIME, "project_id": None}
            for i in range(1, n + 1)]


def llm_calls(mod):
    return [p for _m, p in mod.calls if p.startswith("/api/llm/")]


def run_main(mod, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["kb_maintenance.py"] + list(args))
    return mod.main()


def test_default_budget_is_30(maint, monkeypatch):
    maint.items = make_items(50)
    assert run_main(maint, monkeypatch, "--summary-limit", "100") == 0
    assert maint.DEFAULT_LLM_BUDGET == 30
    assert len(llm_calls(maint)) == 30
    assert maint.BUDGET.skipped == 1  # stopped at the first refusal


def test_budget_exhausted_keeps_incremental_mark(maint, monkeypatch):
    """Work left undone for lack of budget stays in scope for the next run."""
    maint.items = make_items(10)
    run_main(maint, monkeypatch, "--llm-budget", "3")
    assert len(llm_calls(maint)) == 3
    state = json.loads(maint.state_path.read_text(encoding="utf-8"))
    assert state["last_run"] == OLD_MARK


def test_within_budget_advances_incremental_mark(maint, monkeypatch):
    maint.items = make_items(5)
    run_main(maint, monkeypatch)
    assert len(llm_calls(maint)) == 5
    state = json.loads(maint.state_path.read_text(encoding="utf-8"))
    assert state["last_run"] == ITEM_TIME


def test_zero_budget_still_writes_proposal_without_llm(maint):
    """A proposal without a digest is still a proposal; only the model calls stop."""
    maint.BUDGET.__init__(0)
    maint.propose("stale", "路径已不存在", "body", ["stale-1"], dry_run=False)
    assert ("POST", "/api/knowledge") in maint.calls
    assert llm_calls(maint) == []
    assert maint.BUDGET.skipped == 2


def test_failed_requests_still_count(maint):
    """A request that errors still cost the shared service a call."""
    maint.fail_llm = True
    maint.BUDGET.__init__(3)
    done = maint.fill_summaries(make_items(5), lambda msg: None, 20, dry_run=False)
    assert done == 0
    assert len(llm_calls(maint)) == 3
    assert maint.BUDGET.used == 3


def test_negative_budget_rejected(maint, monkeypatch):
    with pytest.raises(SystemExit):
        run_main(maint, monkeypatch, "--llm-budget", "-1")
