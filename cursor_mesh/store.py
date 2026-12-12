"""Write one machine's public folder. Never writes another machine's files."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .secretscan import SecretsFound, scan_text

SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_CARRY = (
    ("percent", "percentSource", "percentMeasuredAt"),
    ("autoPercent", "autoPercentSource", "autoPercentMeasuredAt"),
    ("apiPercent", "apiPercentSource", "apiPercentMeasuredAt"),
    ("includedSpendCents", "includedSpendSource", "spendMeasuredAt"),
    ("totalSpendCents", "totalSpendSource", "totalSpendMeasuredAt"),
    ("limitCents", "limitSource", "limitMeasuredAt"),
    ("onDemandSpendCents", "onDemandSpendSource", "onDemandMeasuredAt"),
    ("apiKeySpendCents", "apiKeySpendSource", "apiKeyMeasuredAt"),
    ("membershipType", "membershipSource", "membershipMeasuredAt"),
    ("billingCycleStart", "billingCycleSource", "cycleMeasuredAt"),
    ("billingCycleEnd", "billingCycleSource", "cycleMeasuredAt"),
)


def machine_dir(data_root: Path, account_id: str, machine_id: str) -> Path:
    if not SAFE_SEGMENT.match(account_id) or not SAFE_SEGMENT.match(machine_id):
        raise ValueError("account id and machine id must be short safe path segments")
    return data_root / account_id / machine_id


def _dump(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def _write_checked(path: Path, text: str) -> None:
    found = scan_text(text, str(path))
    if found:
        raise SecretsFound(found)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def read_json(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def carry_usage(previous: Optional[dict[str, Any]], current: dict[str, Any]) -> dict[str, Any]:
    """Keep the last real measurement when this sample did not measure a field.

    A numeric 0 replaces the previous value. None does not.
    """
    out = dict(current)
    if not previous:
        for value_key, _source_key, measured_key in _CARRY:
            if out.get(value_key) is not None and measured_key not in out:
                out[measured_key] = out.get("sampledAt")
        return out
    carried = False
    for value_key, source_key, measured_key in _CARRY:
        if out.get(value_key) is None and previous.get(value_key) is not None:
            out[value_key] = previous.get(value_key)
            if source_key and previous.get(source_key) is not None:
                out[source_key] = previous.get(source_key)
            out[measured_key] = previous.get(measured_key) or previous.get("sampledAt")
            carried = True
        elif out.get(value_key) is not None:
            out[measured_key] = out.get("sampledAt")
    if carried:
        out["carriedForward"] = True
        out["carriedFrom"] = previous.get("sampledAt")
    return out


def carry_events(previous: Optional[dict[str, Any]], current: dict[str, Any]) -> dict[str, Any]:
    out = dict(current)
    if out.get("models") is not None:
        out["modelsMeasuredAt"] = out.get("sampledAt")
        return out
    if previous and previous.get("models") is not None:
        out["models"] = previous.get("models")
        out["byDay"] = previous.get("byDay") if out.get("byDay") is None else out.get("byDay")
        out["headless"] = previous.get("headless") if out.get("headless") is None else out.get("headless")
        out["source"] = previous.get("source")
        out["modelsMeasuredAt"] = previous.get("modelsMeasuredAt") or previous.get("sampledAt")
        out["carriedForward"] = True
        errors = list(out.get("errors") or [])
        out["errors"] = errors
        return out
    return out


def history_line(usage: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "sampledAt", "percent", "percentSource", "autoPercent", "apiPercent",
        "includedSpendCents", "includedSpendSource", "totalSpendCents",
        "limitCents", "limitSource", "onDemandSpendCents", "apiKeySpendCents",
        "membershipType", "billingCycleStart", "billingCycleEnd",
    )
    return {k: usage.get(k) for k in keys}


def load_manual(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_machine(folder: Path, docs: dict[str, Any]) -> None:
    """Write the six public files.

    History records this attempt before carry-forward, so a later failed
    sample does not pretend the carried number was measured just now.
    """
    folder.mkdir(parents=True, exist_ok=True)
    fresh = docs["usage"]
    usage = carry_usage(read_json(folder / "usage.json"), fresh)
    events = carry_events(read_json(folder / "events.json"), docs["events"])
    _write_checked(folder / "usage.json", _dump(usage))
    line = json.dumps(history_line(fresh), sort_keys=True)
    found = scan_text(line, str(folder / "usage-history.jsonl"))
    if found:
        raise SecretsFound(found)
    with (folder / "usage-history.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    payloads = {
        "events.json": events,
        "local-stats.json": docs["local"],
        "chats.json": docs["chats"],
        "projects.json": docs["projects"],
    }
    for name, payload in payloads.items():
        _write_checked(folder / name, _dump(payload))


def write_status(folder: Path, status: dict[str, Any]) -> None:
    """status.json: last tick attempt for this machine x account (ok or the failure)."""
    folder.mkdir(parents=True, exist_ok=True)
    _write_checked(folder / "status.json", _dump(status))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
