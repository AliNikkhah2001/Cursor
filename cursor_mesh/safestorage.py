"""Decrypt Cursor Electron safeStorage values (cursor-safe-storage:v1:)."""

from __future__ import annotations

import base64
import platform
import subprocess
from typing import Optional

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

PREFIX = "cursor-safe-storage:v1:"


def _pbkdf2_key(password: str, iterations: int = 1) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA1(),
        length=16,
        salt=b"saltysalt",
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def _aes_cbc_decrypt(key: bytes, ciphertext: bytes) -> bytes:
    decryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).decryptor()
    pt = decryptor.update(ciphertext) + decryptor.finalize()
    pad = pt[-1]
    if 1 <= pad <= 16 and pt.endswith(bytes([pad]) * pad):
        return pt[:-pad]
    return pt


def _linux_libsecret_password() -> Optional[str]:
    """Read Chromium OSCrypt v2 password for application=Cursor via Secret Service."""
    # Prefer secret-tool when available
    try:
        r = subprocess.run(
            [
                "secret-tool", "lookup",
                "xdg:schema", "chrome_libsecret_os_crypt_password_v2",
                "application", "Cursor",
            ],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # Prefer in-process dbus; otherwise shell out to system python3 (venv often
    # lacks dbus-python / libdbus headers).
    try:
        import dbus  # type: ignore
        return _linux_libsecret_password_dbus(dbus)
    except Exception:
        pass

    helper = r"""
import dbus, sys
bus = dbus.SessionBus()
service = bus.get_object("org.freedesktop.secrets", "/org/freedesktop/secrets")
iface = dbus.Interface(service, "org.freedesktop.Secret.Service")
unlocked, locked = iface.SearchItems({
    "xdg:schema": "chrome_libsecret_os_crypt_password_v2",
    "application": "Cursor",
})
paths = list(unlocked) + list(locked)
if not paths:
    sys.exit(1)
item_path = str(paths[0])
iface.Unlock([item_path])
_output, session = iface.OpenSession("plain", dbus.String("", variant_level=1))
secrets = iface.GetSecrets([dbus.ObjectPath(item_path)], dbus.ObjectPath(session))
sys.stdout.write(bytes(secrets[item_path][2]).decode())
"""
    try:
        r = subprocess.run(
            ["python3", "-c", helper],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and r.stdout:
            return r.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return None


def _linux_libsecret_password_dbus(dbus) -> Optional[str]:
    bus = dbus.SessionBus()
    service = bus.get_object("org.freedesktop.secrets", "/org/freedesktop/secrets")
    iface = dbus.Interface(service, "org.freedesktop.Secret.Service")
    unlocked, locked = iface.SearchItems({
        "xdg:schema": "chrome_libsecret_os_crypt_password_v2",
        "application": "Cursor",
    })
    paths = list(unlocked) + list(locked)
    if not paths:
        return None
    item_path = str(paths[0])
    iface.Unlock([item_path])
    _output, session = iface.OpenSession("plain", dbus.String("", variant_level=1))
    secrets = iface.GetSecrets([dbus.ObjectPath(item_path)], dbus.ObjectPath(session))
    return bytes(secrets[item_path][2]).decode("utf-8")


def _macos_keychain_password() -> Optional[str]:
    # Account name differs by Cursor build ("Cursor Key" on current macOS builds).
    for account in ("Cursor Key", "Cursor", None):
        cmd = ["security", "find-generic-password", "-w", "-s", "Cursor Safe Storage"]
        if account:
            cmd += ["-a", account]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None


def decrypt_safe_storage(value: str) -> str:
    """Return plaintext. Passes through if not sealed."""
    if not value.startswith(PREFIX):
        return value

    blob = base64.b64decode(value[len(PREFIX):])
    if len(blob) < 4:
        raise ValueError("safe-storage blob too short")

    version = blob[:3]
    ciphertext = blob[3:]
    system = platform.system()

    if version == b"v10" and system == "Darwin":
        # macOS Electron/Chromium: v10 = AES key from Keychain "Cursor Safe Storage", 1003 iterations
        pw = _macos_keychain_password()
        if not pw:
            raise RuntimeError("Could not read Cursor Safe Storage from macOS Keychain.")
        key = _pbkdf2_key(pw, iterations=1003)
        return _aes_cbc_decrypt(key, ciphertext).decode("utf-8")

    if version == b"v10":
        # Linux basic_text / peanuts backend
        key = _pbkdf2_key("peanuts", iterations=1)
        return _aes_cbc_decrypt(key, ciphertext).decode("utf-8")

    if version == b"v11":
        if system == "Linux":
            pw = _linux_libsecret_password()
            if not pw:
                raise RuntimeError(
                    "Could not read Cursor Safe Storage password from libsecret. "
                    "Install libsecret-tools or ensure the session keyring is unlocked."
                )
            key = _pbkdf2_key(pw, iterations=1)
            return _aes_cbc_decrypt(key, ciphertext).decode("utf-8")
        if system == "Darwin":
            pw = _macos_keychain_password()
            if not pw:
                raise RuntimeError("Could not read Cursor Safe Storage from macOS Keychain.")
            # Electron on macOS traditionally uses 1003 iterations for Keychain password
            for iters in (1, 1003):
                try:
                    key = _pbkdf2_key(pw, iterations=iters)
                    return _aes_cbc_decrypt(key, ciphertext).decode("utf-8")
                except Exception:
                    continue
            raise RuntimeError("Failed to decrypt Cursor token with Keychain password.")

    raise ValueError(f"Unsupported safe-storage version: {version!r}")
