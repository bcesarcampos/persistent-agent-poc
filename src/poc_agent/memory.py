"""Cross-thread file memory of sources the watcher already reported.

The harness writes ``data/memory/reported.json`` by renaming a temporary file
in the same directory. The model is not given a tool that writes this file. A later paid run is told, in the user message
only, to leave stored source URLs out of the new summary and not to label
them as previously reported. The harness then deletes those URLs from the
summary it stores. A line is dropped only when that deletion leaves it
dangling, such as a ``feed:`` label or an empty bullet. A heading that never
held the URL stays. The memory file keeps the URLs. Item links that are not
already stored, and that do not already appear in an earlier summary, are kept.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SOURCE_URL = re.compile(r"^source_url:[ \t]*(\S+)", re.MULTILINE)
_HTTPS_URL = re.compile(r"https://[^\s<>\"'`]+")
_URL_TRAILING = ".,;:!?)"
# A line whose only job was to introduce a URL that has now been removed.
# "arXiv feed:" and "- **feed:**" match. A sentence that merely contains
# the word "feed" does not, and neither does "feedback:".
_DANGLING_FEED_LINE = re.compile(
    r"[ \t]*"
    r"(?:[-*+][ \t]*)?"
    r"(?:[*_]{1,2})?"
    r"(?:[A-Za-z][A-Za-z0-9 ._/&'’-]{0,60}[ \t]+)?"
    r"feed"
    r"[ \t]*"
    r"(?:[*_]{1,2})?"
    r":"
    r"[ \t]*"
    r"(?:[*_]{1,2})?"
    r"[ \t]*",
    re.IGNORECASE,
)
# A bullet whose URL was the whole item, left behind as "- " or "*".
_DANGLING_BULLET_LINE = re.compile(r"[ \t]*(?:[-*+]|\d+[.)])[ \t]*")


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


_LIST_REPR_PREFIX = "[{'type':"
_SIGNATURE_MARK = "'signature':"


def usable_summary(value: object) -> str | None:
    """Return a summary later runs may reuse, or None when it is missing.

    ``str()`` of a thinking content list starts with ``[{'type':`` or contains
    ``'signature':``. That value is a missing summary, so an old memory file
    cannot be reused.
    """
    if not isinstance(value, str):
        return None
    if value.strip().startswith(_LIST_REPR_PREFIX) or _SIGNATURE_MARK in value:
        return None
    if not value.strip():
        return None
    return value


def memory_summary_blocks_reuse(data_dir: Path, output_path: Path) -> bool:
    """True when the memory row for ``output_path`` has no usable summary.

    No row for that path does not block reuse. A row whose summary is empty
    or a persisted content-block list does.
    """
    found = False
    summary: object = None
    for record in load_reports(data_dir):
        raw_path = record.get("output_path")
        if not isinstance(raw_path, str) or Path(raw_path) != output_path:
            continue
        found = True
        summary = record.get("summary")
    if not found:
        return False
    return usable_summary(summary) is None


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


def https_urls_in_text(text: str) -> list[str]:
    """https URLs in ``text``, in first-seen order, without trailing punctuation."""
    found: list[str] = []
    for match in _HTTPS_URL.findall(text):
        cleaned = match.rstrip(_URL_TRAILING)
        while cleaned.endswith(")") and cleaned.count("(") < cleaned.count(")"):
            cleaned = cleaned[:-1]
        if cleaned and cleaned not in found:
            found.append(cleaned)
    return found


def stored_summary_urls(data_dir: Path) -> list[str]:
    """https URLs already written into saved summaries, in first-seen order.

    Older runs stored feed endpoints in ``source_urls`` and left item links
    only in the summary text. Those links still count as already reported.
    """
    found: list[str] = []
    for record in load_reports(data_dir):
        summary = usable_summary(record.get("summary"))
        if summary is None:
            continue
        for url in https_urls_in_text(summary):
            if url not in found:
                found.append(url)
    return found


def reported_urls_to_omit(data_dir: Path) -> list[str]:
    """URLs a new summary must leave out: stored sources plus summary links."""
    found: list[str] = []
    for url in [*stored_source_urls(data_dir), *stored_summary_urls(data_dir)]:
        if url not in found:
            found.append(url)
    return found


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
    A line is removed only when a stored URL was stripped from that line and
    what remains is dangling: a ``feed:`` label, or a bullet with nothing
    after the marker. A heading such as ``**arXiv feed:**`` that never
    contained the URL stays, and so does an empty bullet that was already empty.
    """
    targets = sorted({url for url in urls if url}, key=len, reverse=True)
    if not targets:
        return text
    lines = text.splitlines()
    kept: list[str] = []
    edited = False
    dropped = False
    for line in lines:
        updated, removed = _strip_urls_from_line(line, targets)
        if removed and _is_dangling_line(updated):
            edited = True
            dropped = True
            continue
        if updated != line:
            edited = True
        kept.append(updated)
    if not edited:
        return text
    body = "\n".join(kept)
    if dropped:
        return body.strip()
    return body


def _strip_urls_from_line(line: str, urls: list[str]) -> tuple[str, bool]:
    updated = line
    removed = False
    for url in urls:
        if url not in updated:
            continue
        link = re.compile(r"\[([^\]]*)\]\(\s*" + re.escape(url) + r"\s*\)")
        # Do not eat a longer URL that merely starts with this one.
        bare = re.compile(re.escape(url) + r"(?![\w./?=&%#~:+-])")
        replaced = bare.sub("", link.sub(_markdown_title, updated))
        if replaced != updated:
            removed = True
            updated = replaced
    if removed:
        updated = re.sub(r"\[([^\]]*)\]\(\s*\)", _markdown_title, updated)
    return updated, removed


def _is_dangling_line(line: str) -> bool:
    return (
        _DANGLING_FEED_LINE.fullmatch(line) is not None
        or _DANGLING_BULLET_LINE.fullmatch(line) is not None
    )


_APPENDED_LINK_HEADING = "Item links from this fetch that were not placed inline above:"


def append_missing_item_urls(summary: str, item_urls: list[str], omitted: list[str]) -> str:
    """Append item links the summary does not already show and that are not stored.

    Feed endpoints are not item links. A link that is already in the summary
    is not repeated. A link in ``omitted`` was reported before and stays out.
    Each appended link is labeled ``Item link:`` under a heading, so it is
    not a bare bullet sitting apart from the item it belongs to.
    """
    skipped = {url for url in omitted if url}
    missing: list[str] = []
    for url in item_urls:
        if not url or url in skipped or url in summary or url in missing:
            continue
        missing.append(url)
    if not missing:
        return summary
    lines = "\n".join(f"- Item link: {url}" for url in missing)
    block = f"{_APPENDED_LINK_HEADING}\n{lines}"
    if not summary.strip():
        return block
    return f"{summary.rstrip()}\n\n{block}"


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
