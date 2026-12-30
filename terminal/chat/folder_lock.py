"""One lock for the chat folder, shared by every program that uses it.

An identity change and every write of private room secrets hold it from the first look at the files to the last one, so
two programs never mix their files. The system drops it when a program ends, however it ends. Within one ChatStore it is
re-entrant.
"""

import errno
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

LOCK_FILE = ".lock"
WAIT_SEC = 5.0
_AT = 1 << 30                           # locked far past the end: the empty file itself stays readable (Windows)
_TAKEN = (errno.EACCES, errno.EAGAIN, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK))


class FolderBusy(ValueError):
    """Another program holds the folder; nothing was changed."""

    code = "busy"

    def __init__(self):
        super().__init__("Another Libre Terminal window is changing the identity or a private room. Nothing was changed "
                         "here; try again in a moment.")


def _take(fd: int) -> bool:
    """True when the lock is ours, or this disk has no locks (then the folder is used as before, without one)."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, _AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        return e.errno not in _TAKEN
    return True


class FolderLock:
    def __init__(self, folder: Path):
        self._folder = folder
        self._mutex = threading.RLock()
        self._depth = 0
        self._fd = -1

    @contextmanager
    def held(self, wait: float = WAIT_SEC):
        """Hold the folder; FolderBusy after `wait` seconds. Creates the folder and the empty lock file."""
        end = time.monotonic() + wait
        if not self._mutex.acquire(timeout=max(0.0, wait)):
            raise FolderBusy()
        try:
            if self._depth == 0:
                self._folder.mkdir(parents=True, exist_ok=True)
                fd = os.open(self._folder / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
                try:
                    while not _take(fd):
                        if time.monotonic() >= end:
                            raise FolderBusy()
                        time.sleep(0.025)
                except BaseException:
                    os.close(fd)
                    raise
                self._fd = fd
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0:
                    os.close(self._fd)          # closing the file releases the lock
        finally:
            self._mutex.release()
