"""Cross-thread file memory of sources the watcher already reported.

The harness writes ``data/memory/reported.json`` by renaming a temporary file
in the same directory. The model is not given a tool that writes this file. A later paid run is told, in the user message
only, to leave stored source URLs out of the new summary and not to label
them as previously reported. The harness then deletes those URLs from the
summary it stores. The memory file keeps them.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SOURCE_URL = re.compile(r"^source_url:[ \t]*(\S+)", re.MULTILINE)


def memory_path(data_dir: Path) -> Path:
    """Path of the reported-sources file under ``data_dir`` (``POC_DATA_DIR``)."""
    return data_dir / "memory" / "reported.json"


def load_reports(data_dir: Path) -> list[dict[str, Any]]:
    """Return the stored report list. A missing file is an empty list."""
    path = memory_path(data_dir)
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise TypeError(f"{path} must contain a JSON list")
    return [item for item in payload if isinstance(item, dict)]


def stored_source_urls(data_dir: Path) -> list[str]:
    """Source URLs kept in file memory, in first-seen order."""
    found: list[str] = []
    for record in load_reports(data_dir):
        urls = record.get("source_urls") or []
        if not isinstance(urls, list):
            continue
        for url in urls:
            if isinstance(url, str) and url and url not in found:
                found.append(url)
    return found


def source_urls_from_text(text: str) -> list[str]:
    """URLs from ``source_url:`` lines in tool output."""
    return _SOURCE_URL.findall(text)


def omit_note(urls: list[str]) -> str:
    """Local instruction to leave stored URLs out of the next summary.

    This string is appended to the model input. It is not written into the
    summary file and it is not a tool.
    """
    listed = "\n".join(urls)
    return (
        "Leave these source URLs out of the summary. "
        "Do not add a label that they were previously reported.\n"
        f"{listed}"
    )


def model_input(job: str, urls: list[str]) -> str:
    """Job text the model sees. Unchanged when nothing has been reported."""
    if not urls:
        return job
    return f"{job}\n\n{omit_note(urls)}"


def strip_reported_urls(text: str, urls: list[str]) -> str:
    """Remove stored source URLs from a summary. Do not insert a label.

    A markdown link whose target is a stored URL becomes its title as plain
    text. An empty title is dropped, so the summary does not keep ``[title]()``.
    """
    cleaned = text
    for url in sorted({url for url in urls if url}, key=len, reverse=True):
        link = re.compile(r"\[([^\]]*)\]\(\s*" + re.escape(url) + r"\s*\)")
        cleaned = link.sub(_markdown_title, cleaned)
        cleaned = cleaned.replace(url, "")
    return re.sub(r"\[([^\]]*)\]\(\s*\)", _markdown_title, cleaned)


def _markdown_title(match: re.Match[str]) -> str:
    return match.group(1).strip()


def append_report(
    data_dir: Path,
    *,
    thread_id: str,
    feeds: dict[str, str],
    source_urls: list[str],
    summary: str,
    output_path: Path,
) -> Path:
    """Append one paid run to ``reported.json`` and return that path."""
    path = memory_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    records = load_reports(data_dir)
    records.append(
        {
            "thread_id": thread_id,
            "created_at": datetime.now(UTC).isoformat(),
            "feeds": dict(feeds),
            "source_urls": list(source_urls),
            "summary": summary,
            "output_path": str(output_path),
        }
    )
    payload = json.dumps(records, indent=2) + "\n"
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, path)
    return path
