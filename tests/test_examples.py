"""Run the standalone examples end to end (no network, no API keys)."""

import importlib.util
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _run(name: str, capsys):
    path = EXAMPLES / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.main()
    return capsys.readouterr().out


def test_rate_limit_per_user(capsys):
    out = _run("rate_limit_per_user.py", capsys)
    assert "throttled" in out
    assert "retry after" in out


def test_token_budget(capsys):
    out = _run("token_budget.py", capsys)
    assert "kept" in out


def test_connection_pool(capsys):
    out = _run("connection_pool.py", capsys)
    assert "acquired" in out
    assert "stats" in out
