"""One schedule tick: hash the feeds, reuse a summary, or run the agent.

``SCHEDULE_TZ`` and ``SCHEDULE_CRON`` are the owner's local crontab
(once a day at 08:00 America/Sao_Paulo). Cron holds the clock. This module
runs a single tick and does not install a job.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from poc_agent.agent import DEFAULT_JOB, run_thread
from poc_agent.config import Settings, validate_thread_id
from poc_agent.feeds import PUBLIC_FEEDS, FeedFetchError, Opener, fetch_feed
from poc_agent.ledger import Ledger, TriggerRow, utc_now
from poc_agent.memory import memory_summary_blocks_reuse, usable_summary

SCHEDULE_ID = "research-watcher"
SCHEDULE_TZ = "America/Sao_Paulo"
SCHEDULE_CRON = "0 8 * * *"
FAILURE_LOG = "schedule.log"
# The first <updated> before any <entry> is the query time, not a paper.
_FEED_UPDATED = re.compile(r"<updated\b[^>]*>.*?</updated>", re.DOTALL)


@dataclass(frozen=True)
class TickResult:
    """Outcome of one ``schedule --once`` invocation."""

    thread_id: str
    reused: bool
    paid: bool
    output_path: Path | None
    content_hash: str | None
    detail: str
    feed_failures: tuple[str, ...] = ()


def content_hash(feed_id: str, *, opener: Opener | None = None) -> str:
    """SHA-256 hex digest of the canonical string for one fetched feed."""
    return hash_feed_text(canonical_feed_text(feed_id, fetch_feed(feed_id, opener=opener)))


def canonical_feed_text(feed_id: str, text: str) -> str:
    """Text change detection hashes.

    ``fetch_feed`` returns the text the model sees. For arXiv that text is one
    block per entry and does not include the feed-level Atom ``<updated>``
    timestamp, which changes on every fetch. This function still strips a
    feed-level ``<updated>`` when the body is raw Atom. An ``<updated>``
    inside an ``<entry>`` stays, so a changed paper still changes the digest.
    Other feeds are hashed as returned.
    """
    if feed_id != "arxiv":
        return text
    entry_at = text.find("<entry")
    head, tail = (text, "") if entry_at < 0 else (text[:entry_at], text[entry_at:])
    head, _count = _FEED_UPDATED.subn("", head, count=1)
    return head + tail


def hash_feed_text(text: str) -> str:
    """SHA-256 hex digest of a UTF-8 feed string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def combined_hash(feed_hashes: dict[str, str]) -> str:
    """SHA-256 of the canonical JSON object ``{feed_id: digest}``."""
    payload = json.dumps(feed_hashes, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def tick(
    *,
    settings: Settings,
    thread_id: str,
    job: str = DEFAULT_JOB,
    opener: Opener | None = None,
    model: Any | None = None,
    model_factory: Callable[[], Any] | None = None,
) -> TickResult:
    """Fetch every configured feed, then reuse or call ``run_thread``.

    Hashing finishes before a model is constructed. A failed fetch skips the
    model, appends ``data/schedule.log``, and leaves the stored snapshot in
    place. The next tick fetches again.

    ``model_factory`` is called only on the paid path, and only when ``model``
    was not supplied. The reuse path does not call it.
    """
    validate_thread_id(thread_id)
    ledger = Ledger(settings.data_dir / "cost_ledger.sqlite")
    texts: dict[str, str] = {}
    for feed_id in sorted(PUBLIC_FEEDS):
        try:
            text = fetch_feed(feed_id, opener=opener)
        except (FeedFetchError, OSError, TimeoutError) as exc:
            return _record_failure(ledger, settings, thread_id, feed_id, str(exc))
        if text.startswith("Error:"):
            return _record_failure(ledger, settings, thread_id, feed_id, text)
        texts[feed_id] = text

    hashes = {
        feed_id: hash_feed_text(canonical_feed_text(feed_id, text)) for feed_id, text in texts.items()
    }
    digest = combined_hash(hashes)
    detail = json.dumps({"feeds": hashes}, sort_keys=True)
    snapshot = _latest_snapshot(ledger)
    if snapshot is not None and snapshot[0] == hashes and snapshot[1]:
        output_path = Path(snapshot[1])
        if _summary_reusable(settings.data_dir, output_path):
            ledger.record_trigger(
                schedule_id=SCHEDULE_ID,
                thread_id=thread_id,
                content_hash=digest,
                reused=1,
                paid=0,
                output_path=str(output_path),
                detail=detail,
            )
            return TickResult(
                thread_id=thread_id,
                reused=True,
                paid=False,
                output_path=output_path,
                content_hash=digest,
                detail=detail,
            )

    if model is None and model_factory is not None:
        model = model_factory()
    result = run_thread(
        settings=settings,
        thread_id=thread_id,
        job=job,
        model=model,
        opener=opener,
        feed_hashes=hashes,
    )
    ledger.record_trigger(
        schedule_id=SCHEDULE_ID,
        thread_id=thread_id,
        content_hash=digest,
        reused=0,
        paid=1,
        output_path=str(result.output_path),
        detail=detail,
    )
    return TickResult(
        thread_id=thread_id,
        reused=False,
        paid=True,
        output_path=result.output_path,
        content_hash=digest,
        detail=detail,
        feed_failures=result.feed_failures,
    )


def _summary_reusable(data_dir: Path, output_path: Path) -> bool:
    """True when the previous summary file and its memory row can be reused.

    A missing file is not reused. An empty answer, or a stored ``str()`` of a
    thinking content list, is a missing summary as well.
    """
    if not output_path.is_file():
        return False
    if usable_summary(_answer_from_summary_file(output_path)) is None:
        return False
    return not memory_summary_blocks_reuse(data_dir, output_path)


def _answer_from_summary_file(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    marker = "\n## Answer\n"
    parts = text.split(marker, 1)
    if len(parts) == 1:
        return text.strip()
    return parts[1].strip()


def _latest_snapshot(ledger: Ledger) -> tuple[dict[str, str], str] | None:
    """Latest trigger that stored a feed hash map and a summary path."""
    for row in reversed(ledger.list_triggers()):
        found = _feeds_from_row(row)
        if found is not None and row.output_path:
            return found, row.output_path
    return None


def _feeds_from_row(row: TriggerRow) -> dict[str, str] | None:
    if not row.content_hash or not row.detail:
        return None
    try:
        payload = json.loads(row.detail)
    except json.JSONDecodeError:
        return None
    feeds = payload.get("feeds") if isinstance(payload, dict) else None
    if not isinstance(feeds, dict) or not feeds:
        return None
    if not all(isinstance(key, str) and isinstance(value, str) for key, value in feeds.items()):
        return None
    return dict(feeds)


def _record_failure(
    ledger: Ledger,
    settings: Settings,
    thread_id: str,
    feed_id: str,
    error: str,
) -> TickResult:
    detail = f"{feed_id}: {error}"
    path = settings.data_dir / FAILURE_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{utc_now()} {detail}\n")
    ledger.record_trigger(
        schedule_id=SCHEDULE_ID,
        thread_id=thread_id,
        content_hash=None,
        reused=0,
        paid=0,
        output_path=None,
        detail=detail,
    )
    return TickResult(
        thread_id=thread_id,
        reused=False,
        paid=False,
        output_path=None,
        content_hash=None,
        detail=detail,
    )
