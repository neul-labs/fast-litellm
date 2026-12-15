"""The pure-Python modules must import on their own.

``fast_litellm/__init__.py`` falls back to them when the Rust extension is not
available, so an import error here breaks ``import fast_litellm`` for exactly
those users, while CI (which builds the extension) does not notice.
"""

import importlib

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "fast_litellm.diagnostics",
        "fast_litellm.enhanced_monkeypatch",
        "fast_litellm.feature_flags",
        "fast_litellm.performance_monitor",
    ],
)
def test_python_module_imports(module):
    importlib.import_module(module)
