"""Redact secrets and describe JSON shapes without values."""

from __future__ import annotations

import re
from typing import Any

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*")
TOKEN_RE = re.compile(
    r"(?i)(WorkosCursorSessionToken|cursor-safe-storage:|ghp_|github_pat_|crsr_|sk-|xox[baprs]-|AKIA)[A-Za-z0-9_\-./:+]{0,80}"
)
HOME_RE = re.compile(r"(?:/Users|/home)/[^\s\"']+")


def redact(text: str, limit: int = 180) -> str:
    """Remove emails, tokens, and home paths. Safe to print or store."""
    if not text:
        return ""
    out = EMAIL_RE.sub("[email]", text)
    out = JWT_RE.sub("[jwt]", out)
    out = TOKEN_RE.sub("[secret]", out)
    out = HOME_RE.sub("[path]", out)
    out = out.replace("\n", " ").replace("\r", " ")
    if len(out) > limit:
        out = out[: limit - 1] + "…"
    return out


def shape_of(obj: Any, depth: int = 0) -> str:
    """Type-and-keys summary. Never includes values."""
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "bool"
    if isinstance(obj, (int, float)):
        return "number"
    if isinstance(obj, str):
        return "string"
    if isinstance(obj, list):
        if not obj:
            return "list len=0"
        inner = shape_of(obj[0], depth + 1) if depth < 2 else "value"
        return f"list len={len(obj)} of {inner}"
    if isinstance(obj, dict):
        keys = ",".join(sorted(str(k) for k in obj.keys())[:16])
        extra = ""
        if depth < 1:
            bits = []
            for k in ("planUsage", "individualUsage", "plan", "tokenUsage", "onDemand"):
                val = obj.get(k)
                if isinstance(val, dict):
                    sub = ",".join(sorted(str(s) for s in val.keys())[:10])
                    bits.append(f"{k}{{{sub}}}")
            if bits:
                extra = " " + " ".join(bits)
        return f"object keys={keys}{extra}"
    return type(obj).__name__
