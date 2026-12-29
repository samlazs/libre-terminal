"""Coordination for the local saved work file. Callers hold this lock through readback."""
import hashlib
import os
import secrets
import time
from contextlib import contextmanager

WAIT = 1.5


@contextmanager
def locked(directory, mutex):
    # The lock survives replacement of state.json and is shared by different UI ports.
    end = time.monotonic() + WAIT
    if not mutex.acquire(timeout=WAIT):
        raise TimeoutError("another window is saving")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with (directory.parent / ".state-lock").open("a+b") as handle:
            while True:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise TimeoutError("another window is saving") from None
                    time.sleep(0.025)
            handle.seek(0)
            if not handle.read(1):
                handle.write(secrets.token_bytes(16))
                handle.flush()
                os.fsync(handle.fileno())
            handle.seek(0)
            identity = handle.read(16)
            if len(identity) != 16:
                raise OSError("invalid saved work identity")
            yield hashlib.sha256(identity + os.fsencode(directory.resolve()) + b"/default").hexdigest()[:24]
    finally:
        mutex.release()


def token(scope, path):
    return scope + "." + (hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "empty")


def replace(tmp, path, durable):
    if durable and os.name == "nt":
        import ctypes
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        if not move(str(tmp), str(path), 0x1 | 0x8):  # replace existing, write through
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(tmp, path)
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def preserve(path, data):
    with path.open("xb") as copy:
        copy.write(data)
        copy.flush()
        os.fsync(copy.fileno())


def remember(path, write):
    marker = path.parent.parent / ".state-initialized"
    if not marker.exists():
        write(marker, "1", durable=True)


def missing(path):
    return not path.exists() and ((path.parent.parent / ".state-initialized").exists()
                                  or any(path.parent.glob("state.????????.bak.json")))
