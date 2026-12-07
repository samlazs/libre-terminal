"""Seal small secrets to this Windows account (DPAPI), and write them to disk atomically.

protect() / unprotect() wrap CryptProtectData / CryptUnprotectData with a caller-chosen entropy (each store uses its
own, so one store's blob never opens as another's), no UI, and the plaintext buffers zeroed after use. They raise
OSError outside Windows and ValueError when DPAPI refuses (wrong entropy, another account, damaged data).

seal_file() / unseal_file() keep one sealed blob in a file: DPAPI on Windows; elsewhere, where there is no DPAPI, the
data is written as is to a file only its owner can read (0600). Writes go through a temporary file in the same folder
and local_paths.replace_file(), so a crash never leaves half a file. Standard library only.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

import local_paths

CRYPTPROTECT_UI_FORBIDDEN = 0x01


def _dpapi(data: bytes, entropy: bytes, protect: bool, description: str = "") -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR if protect else ctypes.c_void_p,
                   ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL

    data, entropy = bytes(data), bytes(entropy)
    in_buf = ctypes.create_string_buffer(data, max(1, len(data)))
    ent_buf = ctypes.create_string_buffer(entropy, max(1, len(entropy)))
    blob_in = _Blob(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    blob_ent = _Blob(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    try:
        ok = fn(ctypes.byref(blob_in), (description or None) if protect else None,
                ctypes.byref(blob_ent) if entropy else None, None, None, CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(blob_out))
        if not ok:
            raise ValueError("DPAPI could not " + ("seal" if protect else "open") + " the data")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            if blob_out.pbData:
                ctypes.memset(blob_out.pbData, 0, blob_out.cbData)
                kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))
    finally:
        ctypes.memset(in_buf, 0, max(1, len(data)))


def protect(data: bytes, entropy: bytes, description: str = "libre-terminal") -> bytes:
    """Seal data to the current Windows account. OSError outside Windows, ValueError if DPAPI refuses."""
    return _dpapi(data, entropy, True, description)


def unprotect(data: bytes, entropy: bytes) -> bytes:
    """Open a blob sealed by protect() with the same entropy. OSError outside Windows, ValueError if DPAPI refuses."""
    return _dpapi(data, entropy, False)


def _write_private(path: Path, data: bytes) -> None:
    """Write data to path through an owner-only temporary file in the same folder, then replace path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        local_paths.replace_file(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def seal_file(path: Path, data: bytes, entropy: bytes, description: str = "libre-terminal") -> None:
    """Store data in path: sealed with DPAPI on Windows, an owner-only (0600) file elsewhere. Atomic."""
    blob = protect(data, entropy, description) if sys.platform == "win32" else bytes(data)
    _write_private(Path(path), blob)


def unseal_file(path: Path, entropy: bytes) -> bytes | None:
    """The data stored by seal_file(), or None when the file does not exist. ValueError if it cannot be opened."""
    try:
        blob = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    return unprotect(blob, entropy) if sys.platform == "win32" else blob
