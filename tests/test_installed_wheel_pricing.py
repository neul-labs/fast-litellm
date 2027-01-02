"""The pricing table must survive `pip install`, not only `cargo run`.

`OUT_DIR` is unset in an installed wheel, so before this change a wheel loaded no
prices and every model silently fell back to the built-in defaults. These build a
wheel with maturin, install it into a fresh venv outside the checkout, and price a
known model through the Rust table (`SimpleTokenCounter.estimate_cost`), so the
assertions read the table the wheel really loaded.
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

# LiteLLM's own cost_per_token prices from litellm.model_cost in Python and never
# reaches the Rust table, so the script calls the Rust counter directly. The table
# loads on first use, so the status is read after the lookup.
SCRIPT = """
import json
from fast_litellm._rust import SimpleTokenCounter, get_pricing_status

price = SimpleTokenCounter().estimate_cost(1000, 0, "gpt-3.5-turbo")
status = get_pricing_status()
print(json.dumps({
    "json_loaded": status["json_loaded"],
    "models_loaded": status["models_loaded"],
    "price": float(price),
}))
"""


def _venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


@pytest.fixture(scope="module")
def installed_venv(tmp_path_factory) -> Path:
    """A venv outside the checkout with the built wheel installed."""
    if shutil.which("maturin") is None:
        pytest.skip("maturin is not installed")

    work = tmp_path_factory.mktemp("wheel")
    subprocess.run(
        ["maturin", "build", "--release", "--out", str(work / "dist")],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    wheels = list((work / "dist").glob("*.whl"))
    assert wheels, "maturin produced no wheel"

    venv = work / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    subprocess.run(
        [str(_venv_python(venv)), "-m", "pip", "install", "-q", str(wheels[0])],
        check=True,
    )
    return venv


def _run(venv: Path, cwd: Path, env: dict[str, str] | None = None) -> dict:
    """Run inside the venv from `cwd`, so a local model_prices.json can matter.

    An inherited FAST_LITELLM_PRICING_FILE is dropped, so the default cases measure
    the embedded table; a test that wants the override passes it in `env`.
    """
    cwd.mkdir(parents=True, exist_ok=True)
    base = {k: v for k, v in os.environ.items() if k != "FAST_LITELLM_PRICING_FILE"}
    proc = subprocess.run(
        [str(_venv_python(venv)), "-c", SCRIPT],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**base, **(env or {})},
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_installed_wheel_loads_the_embedded_table(installed_venv, tmp_path):
    """An installed wheel prices a known model from outside the checkout."""
    result = _run(installed_venv, tmp_path / "elsewhere")
    assert result["json_loaded"] is True
    assert result["models_loaded"] > 1, "the wheel carries no pricing table"
    assert result["price"] > 0


def test_a_stray_pricing_json_is_ignored_without_the_env_var(installed_venv, tmp_path):
    """The old working-directory fallback no longer overrides the table by accident."""
    cwd = tmp_path / "with_file"
    cwd.mkdir()
    zero = {"input_cost_per_token": 0.0, "output_cost_per_token": 0.0}
    (cwd / "model_prices.json").write_text(json.dumps({"gpt-3.5-turbo": zero}))

    stray = _run(installed_venv, cwd)
    assert stray["models_loaded"] > 1, "the stray one-model file replaced the table"
    assert stray["price"] > 0

    # The same file named in the env var does replace the table, so the run above
    # really had a file it could have picked up.
    named = _run(
        installed_venv,
        cwd,
        {"FAST_LITELLM_PRICING_FILE": str(cwd / "model_prices.json")},
    )
    assert named["models_loaded"] == 1
    assert named["price"] == 0.0
