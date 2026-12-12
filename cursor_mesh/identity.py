"""Detect current machine and Cursor account from local state."""

from __future__ import annotations

import platform
import socket
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import AccountConfig, MachineConfig, MeshConfig


def cursor_user_dir() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Cursor" / "User"
    if system == "Linux":
        return Path.home() / ".config" / "Cursor" / "User"
    raise RuntimeError(f"Unsupported platform: {system}")


def global_db_path() -> Path:
    return cursor_user_dir() / "globalStorage" / "state.vscdb"


def read_item(key: str) -> Optional[str]:
    db = global_db_path()
    if not db.exists():
        return None
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = con.execute(
            "SELECT value FROM ItemTable WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return None
        val = row[0]
        if isinstance(val, bytes):
            return val.decode("utf-8", errors="replace")
        return str(val)
    finally:
        con.close()


@dataclass
class Identity:
    hostname: str
    machine: Optional[MachineConfig]
    email: Optional[str]
    auth_id: Optional[str]
    membership: Optional[str]
    account: Optional[AccountConfig]
    known_machine: bool
    known_account: bool


def match_account(cfg: MeshConfig, email: Optional[str], auth_id: Optional[str]) -> Optional[AccountConfig]:
    email_l = (email or "").lower()
    auth = auth_id or ""
    for acct in cfg.accounts:
        if acct.match_auth_id and acct.match_auth_id == auth:
            return acct
        if acct.match_email and email_l and acct.match_email.lower() in email_l:
            return acct
        if acct.handle and email_l and acct.handle.lower() in email_l:
            return acct
    return None


def detect_identity(cfg: MeshConfig) -> Identity:
    hostname = socket.gethostname()
    machine = cfg.machines.get(hostname)
    email = read_item("cursorAuth/cachedEmail")
    auth_id = read_item("adminSettings.cachedAuthId") or read_item("glass.lastSignedInAuthId")
    membership = read_item("cursorAuth/stripeMembershipType")
    account = match_account(cfg, email, auth_id)
    return Identity(
        hostname=hostname,
        machine=machine,
        email=email,
        auth_id=auth_id,
        membership=membership,
        account=account,
        known_machine=machine is not None,
        known_account=account is not None,
    )


def format_identity(ident: Identity) -> str:
    lines = [
        f"hostname:   {ident.hostname}",
        f"machine:    {ident.machine.id if ident.machine else '(unconfigured)'} "
        f"{'— ' + ident.machine.label if ident.machine else ''}",
        f"email:      {ident.email or '(none)'}",
        f"auth_id:    {ident.auth_id or '(none)'}",
        f"membership: {ident.membership or '(unknown)'}",
        f"account:    {ident.account.handle if ident.account else '(unmatched)'} "
        f"[{ident.account.id if ident.account else '-'}]",
    ]
    return "\n".join(lines)
