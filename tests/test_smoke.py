"""Scaffold checks for the package, local-only files, and CI pins.

These tests import the local package and inspect repository files. They must
not call a model or any network API.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import poc_agent

REPO_ROOT = Path(__file__).resolve().parents[1]

IGNORED_PATHS = (
    ".env",
    ".env.local",
    "data/memory.json",
    "checkpoints.sqlite",
    "checkpoints.sqlite-wal",
    "checkpoints.sqlite-shm",
    "checkpoints.sqlite-journal",
    "checkpoints.sqlite3",
    "checkpoints.sqlite3-wal",
    "checkpoints.sqlite3-shm",
    "checkpoints.sqlite3-journal",
    "state.db",
    "state.db-wal",
    "state.db-shm",
    "state.db-journal",
)

TRACKED_PATHS = (
    ".env.example",
    "lib/helper.py",
    "README.md",
)

NETWORK_MODULES = (
    "anthropic",
    "httpx",
    "httpx2",
    "langchain",
    "langgraph",
    "langsmith",
    "requests",
)


def test_package_imports() -> None:
    assert poc_agent.__version__ == "0.1.0"


def test_import_does_not_load_network_clients() -> None:
    script = (
        "import sys\n"
        "import poc_agent\n"
        f"loaded = [name for name in {NETWORK_MODULES!r} if name in sys.modules]\n"
        "raise SystemExit(0 if not loaded else f'imported {loaded}')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout


def _is_ignored(path: str) -> bool:
    completed = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", path],
        cwd=REPO_ROOT,
        check=False,
    )
    return completed.returncode == 0


def test_secret_and_checkpoint_paths_are_ignored() -> None:
    missing = [path for path in IGNORED_PATHS if not _is_ignored(path)]
    assert missing == []


def test_example_env_and_library_paths_are_not_ignored() -> None:
    ignored = [path for path in TRACKED_PATHS if _is_ignored(path)]
    assert ignored == []


def test_toolchain_pins_are_recorded() -> None:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    lockfile = (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert 'requires = ["hatchling==1.33.0"]' in pyproject
    assert 'required-version = "==0.13.15"' in pyproject
    assert "hatchling==1.33.0" in pyproject
    assert "sha256:415290b84f464d2884303fca8974d38e7b85579069fab02a15db0828fbb1446d" in pyproject
    assert 'name = "hatchling", specifier = "==1.33.0"' in lockfile
    assert "sha256:415290b84f464d2884303fca8974d38e7b85579069fab02a15db0828fbb1446d" in lockfile


def test_ci_workflow_is_read_only_and_pinned() -> None:
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in workflow
    assert workflow.count("persist-credentials: false") == 3
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951" in workflow
    assert "require-checksums: true" in workflow
    assert "0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab" in workflow
    assert "actions/checkout@v7" not in workflow
    assert "astral-sh/setup-uv@v10.4.2" not in workflow
