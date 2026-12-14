"""Smoke test for the scaffold.

Imports the local package only. Must not call a model or any network API.
"""

import poc_agent


def test_package_imports() -> None:
    assert poc_agent.__version__ == "0.1.0"
