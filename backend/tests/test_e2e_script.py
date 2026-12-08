"""scripts/e2e_verify.py finds KB_API_TOKEN in the documented order and
attaches it to every request without printing it."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "e2e_verify.py"


@pytest.fixture()
def e2e(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KB_API_TOKEN", raising=False)
    spec = importlib.util.spec_from_file_location("e2e_verify_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_no_token_anywhere_means_no_header(e2e):
    assert e2e.resolve_token() == ("", "")


def test_credentials_file_is_last_resort(e2e, tmp_path):
    _write(tmp_path / ".claude" / "kb-credentials", "KB_BASE_URL=http://x\nKB_API_TOKEN=from-creds\n")
    assert e2e.resolve_token() == ("from-creds", "~/.claude/kb-credentials")


def test_backend_env_beats_credentials(e2e, tmp_path):
    _write(tmp_path / ".claude" / "kb-credentials", "KB_API_TOKEN=from-creds\n")
    _write(tmp_path / ".kb_backend.env", "# comment\nQWEN_MODEL=m\nKB_API_TOKEN=from-backend-env\n")
    assert e2e.resolve_token() == ("from-backend-env", "~/.kb_backend.env")


def test_environment_beats_files(e2e, tmp_path, monkeypatch):
    _write(tmp_path / ".kb_backend.env", "KB_API_TOKEN=from-backend-env\n")
    monkeypatch.setenv("KB_API_TOKEN", "from-env")
    assert e2e.resolve_token() == ("from-env", "环境变量 KB_API_TOKEN")


def test_blank_value_falls_through(e2e, tmp_path):
    _write(tmp_path / ".kb_backend.env", "KB_API_TOKEN=\n")
    _write(tmp_path / ".claude" / "kb-credentials", "KB_API_TOKEN=from-creds\n")
    assert e2e.resolve_token()[0] == "from-creds"


def test_header_is_bearer(e2e, monkeypatch):
    monkeypatch.setattr(e2e, "TOKEN", "abc")
    assert e2e.auth_headers() == {"Authorization": "Bearer abc"}
    monkeypatch.setattr(e2e, "TOKEN", "")
    assert e2e.auth_headers() == {}
