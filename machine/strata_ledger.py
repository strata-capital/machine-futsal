"""Strata Sports shared contract: append-only, hash-chained position ledger.

This file is byte-identical in every machine (digest pinned by the shared-contract test).
Do not edit it in one repository only.

A published forecast is a ``POSITION_OPENED`` event and its result a separate
``POSITION_SETTLED`` event. Nothing is ever rewritten: an event id that already exists with a
different content is an error, and the same event is idempotent.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
POSITION_OPENED = "POSITION_OPENED"
POSITION_SETTLED = "POSITION_SETTLED"


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    event_id: str
    event_type: str
    occurred_at: str
    payload: dict[str, Any]
    previous_hash: str
    event_hash: str


def _canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _hash_event(body: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(body)).hexdigest()


def _parse_event(raw: object, *, line_number: int) -> LedgerEvent:
    if not isinstance(raw, dict):
        raise ValueError(f"ledger line {line_number} must be an object")
    event_id = str(raw.get("event_id", "")).strip()
    event_type = str(raw.get("event_type", "")).strip()
    if not event_id or not event_type:
        raise ValueError("ledger event identity is missing")
    try:
        occurred_at = datetime.fromisoformat(str(raw["occurred_at"]))
    except (KeyError, ValueError) as exc:
        raise ValueError("ledger occurred_at is invalid") from exc
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise ValueError("ledger occurred_at must be timezone-aware")
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("ledger payload must be an object")
    previous_hash = str(raw.get("previous_hash", ""))
    event_hash = str(raw.get("event_hash", ""))
    if len(previous_hash) != 64 or len(event_hash) != 64:
        raise ValueError("ledger hashes are malformed")
    return LedgerEvent(
        event_id=event_id,
        event_type=event_type,
        occurred_at=occurred_at.isoformat(),
        payload=dict(payload),
        previous_hash=previous_hash,
        event_hash=event_hash,
    )


def _verified_events(path: str | Path) -> list[LedgerEvent]:
    source = Path(path)
    if not source.exists():
        return []
    previous = GENESIS_HASH
    seen_ids: set[str] = set()
    events: list[LedgerEvent] = []
    for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line:
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"ledger line {line_number} is not valid JSON") from exc
        event = _parse_event(raw, line_number=line_number)
        if event.event_id in seen_ids:
            raise ValueError(f"duplicate ledger event_id: {event.event_id}")
        seen_ids.add(event.event_id)
        if event.previous_hash != previous:
            raise ValueError("ledger hash chain is broken")
        body = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "payload": event.payload,
            "previous_hash": event.previous_hash,
        }
        expected = _hash_event(body)
        if expected != event.event_hash:
            raise ValueError("ledger event hash mismatch")
        previous = expected
        events.append(event)
    return events


def append_event(
    path: str | Path,
    *,
    event_id: str,
    event_type: str,
    payload: dict[str, Any],
    occurred_at: datetime | None = None,
) -> LedgerEvent:
    identity = str(event_id or "").strip()
    kind = str(event_type or "").strip()
    if not identity or not kind:
        raise ValueError("ledger event_id and event_type are required")
    if not isinstance(payload, dict) or not payload:
        raise ValueError("ledger payload must be a non-empty object")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # Verify the full chain before trusting its tail. A corrupted historical
    # ledger must never be extended.
    existing = _verified_events(target)
    for event in existing:
        if event.event_id != identity:
            continue
        if event.event_type == kind and event.payload == payload:
            return event
        raise ValueError(f"duplicate ledger event_id: {identity}")

    timestamp = occurred_at or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("ledger occurred_at must be timezone-aware")
    previous = existing[-1].event_hash if existing else GENESIS_HASH
    body = {
        "event_id": identity,
        "event_type": kind,
        "occurred_at": timestamp.isoformat(),
        "payload": dict(payload),
        "previous_hash": previous,
    }
    event = LedgerEvent(
        event_id=identity,
        event_type=kind,
        occurred_at=timestamp.isoformat(),
        payload=dict(payload),
        previous_hash=previous,
        event_hash=_hash_event(body),
    )
    serialized = json.dumps(
        asdict(event),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
        handle.flush()
    return event


def verify_ledger(path: str | Path) -> int:
    return len(_verified_events(path))


def read_events(path: str | Path) -> list[LedgerEvent]:
    """Return the fully verified append-only ledger."""
    return _verified_events(path)


def opened_positions(events: Iterable[LedgerEvent]) -> dict[str, dict[str, Any]]:
    """Published positions by ``position_id`` (the first publication is final)."""
    opened: dict[str, dict[str, Any]] = {}
    for event in events:
        position_id = str(event.payload.get("position_id") or "")
        if event.event_type == POSITION_OPENED and position_id:
            opened.setdefault(position_id, dict(event.payload))
    return opened


def settled_positions(events: Iterable[LedgerEvent]) -> dict[str, dict[str, Any]]:
    settled: dict[str, dict[str, Any]] = {}
    for event in events:
        position_id = str(event.payload.get("position_id") or "")
        if event.event_type == POSITION_SETTLED and position_id:
            settled.setdefault(position_id, dict(event.payload))
    return settled


def open_event_id(position_id: str) -> str:
    return f"{position_id}:open"


def settled_event_id(position_id: str) -> str:
    return f"{position_id}:settled"
