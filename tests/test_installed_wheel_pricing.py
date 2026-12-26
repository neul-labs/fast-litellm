"""The pricing table must survive `pip install`, not only `cargo run`.

`OUT_DIR` is unset in an installed wheel, so before this change a wheel loaded no
prices and every model silently fell back to the built-in defaults. These build a
wheel with maturin, install it into a fresh venv outside the checkout, and assert
the table is really there: `json_loaded` true and a known model costing more than
zero tokens-for-dollars.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

SCRIPT = """
import json
from fast_litellm._rust import get_pricing_status
from litellm import cost_per_token

prompt_cost, _ = cost_per_token(model="gpt-3.5-turbo", prompt_tokens=1000, completion_tokens=0)
# Read the status after the lookup, so it reports the table the lookup actually used.
status = get_pricing_status()
print(json.dumps({"json_loaded": status["json_loaded"], "price": float(prompt_cost)}))
"""


@pytest.fixture(scope="module")
def installed_venv(tmp_path_factory) -> Path:
    """A venv outside the checkout with the built wheel installed."""
    if shutil.which("maturin") is None:
        pytest.skip("maturin is not installed")

    work = tmp_path_factory.mktemp("wheel")
    subprocess.run(
        ["maturin", "build", "--release", "--out", str(work / "dist")],
        cwd=REPO, check=True, capture_output=True,
    )
    wheels = list((work / "dist").glob("*.whl"))
    assert wheels, "maturin produced no wheel"

    venv = work / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    py = venv / "bin" / "python"
    subprocess.run([str(py), "-m", "pip", "install", "-q", str(wheels[0])], check=True)
    return venv


def _run(venv: Path, cwd: Path, env: dict[str, str] | None = None) -> dict:
    """Run inside the venv from `cwd`, so a local model_prices.json can matter.

    An inherited FAST_LITELLM_PRICING_FILE is dropped, so the default cases measure
    the embedded table; a test that wants the override passes it in `env`.
    """
    cwd.mkdir(parents=True, exist_ok=True)
    base = {k: v for k, v in os.environ.items() if k != "FAST_LITELLM_PRICING_FILE"}
    base["PATH"] = str(venv / "bin") + os.pathsep + os.environ["PATH"]
    proc = subprocess.run(
        [str(venv / "bin" / "python"), "-c", SCRIPT],
        cwd=cwd, capture_output=True, text=True,
        env={**base, **(env or {})},
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_installed_wheel_loads_the_embedded_table(installed_venv, tmp_path):
    """An installed wheel prices a known model, from a directory that is not the checkout."""
    result = _run(installed_venv, tmp_path / "elsewhere")
    assert result["json_loaded"] is True
    assert result["price"] > 0, "a known model kept a zero price: the table did not load"


def test_a_stray_pricing_json_is_ignored_without_the_env_var(installed_venv, tmp_path):
    """The old working-directory fallback no longer overrides the table by accident."""
    cwd = tmp_path / "with_file"
    cwd.mkdir()
    (cwd / "model_prices.json").write_text(
        json.dumps({"gpt-3.5-turbo": {"input_cost_per_token": 0.0, "output_cost_per_token": 0.0}})
    )

    assert _run(installed_venv, cwd)["price"] > 0

    named = _run(installed_venv, cwd, {"FAST_LITELLM_PRICING_FILE": str(cwd / "model_prices.json")})
    assert named["price"] == 0.0, "the named override file did replace the table, so the run is meaningful"
