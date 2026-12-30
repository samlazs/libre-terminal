"""Every file step of an identity change, taken through a kill, a full disk, a locked file and a bad passphrase, offline.

Covers four folders (Mac or Linux with a passphrase; the same with the room file of an earlier change still waiting;
Windows; Windows with a room file sealed by a passphrase identity). A trial run lists the steps of the change: each file
opened, written, renamed or removed, and each write to chat.db. Then the change runs again once per step and fault. After
each: the identity in memory is the one on disk, that identity opens every private room, the app goes on (a new room, one
more change of identity) and all of it opens after a restart. Each folder runs in its own process, side by side.

  test_chat_identity_faults.py --table    also prints the table, one line per folder, fault and step
"""

import errno
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import test_chat_keys as base
from _common import check, done, make_tmp_dir

from chat import service as SV  # noqa: E402
from chat import store as ST  # noqa: E402
from chat.service import ChatService  # noqa: E402

PASS, NAMES = base.PASS, base.NAMES
FOLDERS = {"passphrase": "linux", "passphrase, room file waiting": "linux", "DPAPI": "win32", "DPAPI, sealed rooms": "win32"}
KEYS = [base.key(n) for n in ("alice", "bob", "carol", "dave")]
OWNER = {pk: n for (_, pk), n in zip(KEYS, "ABCD")}
real_fsync, real_sleep = os.fsync, time.sleep
_watch = [None]                          # the running watcher, called (step, file name) before every step


def _audit(event, args):
    w = _watch[0]
    if w is None:
        return
    if event == "open" and isinstance(args[0], str) and w.folder in args[0]:
        w.step("read" if args[1] else "write", args[0])         # a mode: open() to read; none: os.open() of a new file
    elif event in ("os.rename", "os.link", "os.remove"):
        w.step({"os.rename": "rename", "os.link": "rename", "os.remove": "remove"}[event], *[str(a) for a in args[:2]])


sys.addaudithook(_audit)


class Watch:
    """Lists the steps; from step `at` on it makes the matching ones fail. kind: "" (list only), "full", "locked"."""

    def __init__(self, folder, kind="", at=0, copies=None):
        self.folder, self.kind, self.at, self.copies = str(folder), kind, at, copies
        self.steps, self.file, self.busy = [], None, False

    def step(self, what, *paths):
        if self.busy:
            return
        names = [Path(p).name for p in paths if self.folder in p]
        if not names or any(n.startswith((ST.DB_FILE + "-", ".lock")) for n in names):
            return
        shown = " > ".join("temp file" if n.endswith(".tmp") else "<tag>".join((n[:13], n[29:])) if n.startswith("rooms.sealed.")
                           and len(n) > 20 else n for n in names)
        self.busy = True
        try:
            self.steps.append(f"{what} {shown}")
            if self.copies is not None:                 # what a kill right before this step leaves
                copy = make_tmp_dir("chat-fault-copy-")
                for p in Path(self.folder).iterdir():
                    if p.is_file():
                        shutil.copyfile(p, copy / p.name)
                self.copies.append((self.steps[-1], copy))
        finally:
            self.busy = False
        if self.kind == "full" and len(self.steps) > self.at and what in ("write", "flush", "db"):
            if what == "db":
                raise sqlite3.OperationalError("database or disk is full")
            raise OSError(errno.ENOSPC, "No space left on device")
        if self.kind == "locked" and what != "db":
            if len(self.steps) == self.at + 1:
                self.file = names[0]
            if self.file in names:                      # the same file stays locked until the end of the change
                raise PermissionError(errno.EACCES, "in use by another program", self.file)

    def __enter__(self):
        def fsync(fd):
            self.step("flush", str(Path(self.folder) / ".x.tmp"))
            real_fsync(fd)
        os.fsync, time.sleep = fsync, lambda s: None
        _watch[0] = self
        return self

    def __exit__(self, *exc):
        _watch[0] = None
        os.fsync, time.sleep = real_fsync, real_sleep


def make(folder):
    """-> (template folder, its rooms, the identity before, the one after)."""
    d = make_tmp_dir("chat-fault-")
    rooms = base.prepare(d, FOLDERS[folder], sealed_on_windows=folder.endswith("sealed rooms"))
    if folder.endswith("waiting"):
        s = ST.ChatStore(d)
        s.stage_room_secrets(rooms, KEYS[1][0])
        s.save_identity(KEYS[1][0], PASS)
        s.close()
        return d, rooms, 1, 2
    return d, rooms, 0, 1


def start(template):
    d = make_tmp_dir("chat-fault-run-")
    for p in template.iterdir():
        shutil.copyfile(p, d / p.name)
    svc = ChatService(d)
    real = svc.store.set_meta

    def set_meta(k, v):
        if _watch[0] is not None:
            _watch[0].step("db", str(d / k))
        real(k, v)
    svc.store.set_meta = set_meta
    return d, svc


def unlock(svc, folder):
    """Unlock; where a room file waits, rooms.sealed is in use just then, so that it still waits when the change starts."""
    real = ST.local_paths.replace_file

    def replace(tmp, path, *a, **kw):
        if str(path).endswith(ST.ROOMS_SEALED):
            raise PermissionError(errno.EACCES, "in use by another program")
        return real(tmp, path, *a, **kw)
    if folder.endswith("waiting"):
        ST.local_paths.replace_file = replace
    try:
        svc.unlock_identity(PASS)
    finally:
        ST.local_paths.replace_file = real
    waits = any(n.endswith(".next") for n in base.files(svc.store.dir))
    assert waits == folder.endswith("waiting"), "the folder is as described"


def after(d, svc, rooms):
    """-> (the saved identity, "" or what is wrong) once the fault is over, in the same session and after restarts."""
    try:
        held = svc.status()["identity"]["pubkey"]
        now = make_tmp_dir("chat-fault-now-")
        for p in d.iterdir():
            if p.is_file():
                shutil.copyfile(p, now / p.name)
        pub, got, usable = base.reopened(now)
        if pub != held:
            return pub, "memory and disk hold different identities"
        if got != rooms or usable != NAMES:
            return pub, f"after a restart {len(got)} of 3 rooms open"
        svc.create_private_room("Next")
        svc.shutdown()
        if base.reopened(d)[::2] != (pub, [*NAMES, "Next"]):
            return pub, "after one more room not every room opens"
        more = ChatService(d)
        more.unlock_identity(PASS)
        more.import_identity(KEYS[3][0].hex(), PASS, replace=True)
        more.shutdown()
        if base.reopened(d)[::2] != (KEYS[3][1], [*NAMES, "Next"]):
            return pub, "after one more change not every room opens"
        left = [n for n in base.files(d) if n.endswith((".next", ".tmp"))]
        return pub, f"left behind: {left}" if left else ""
    finally:
        svc.shutdown()


def run(folder):
    """-> [[fault, step, identity afterwards, "" or what is wrong]]."""
    base.on(FOLDERS[folder])
    template, rooms, old, new = make(folder)
    allowed, out, copies = {KEYS[old][1], KEYS[new][1]}, [], []

    def change(svc, passphrase=PASS, secret=None):
        svc.import_identity(secret or KEYS[new][0].hex(), passphrase, replace=True)

    def note(fault, step, pub, wrong, want=None):
        if not wrong and pub not in (want or allowed):
            wrong = f"unexpected identity {pub[:8]}"
        out.append([fault, step, OWNER.get(pub, "?"), wrong])

    d, svc = start(template)
    unlock(svc, folder)
    with Watch(d, copies=copies) as w:
        change(svc)
    steps = w.steps
    note("none", "-", *after(d, svc, rooms), {KEYS[new][1]})
    for step, copy in copies:
        pub, got, usable = base.reopened(copy)
        wrong = "" if got == rooms and usable == NAMES else f"{len(got)} of 3 rooms open"
        note("killed before", step, pub, wrong)
    for kind, label, kinds in (("full", "disk full from", ("write", "flush", "db")), ("locked", "file locked from", ("read", "write", "rename", "remove"))):
        for i, step in enumerate(steps):
            if step.split()[0] not in kinds:
                continue
            d, svc = start(template)
            unlock(svc, folder)
            failed = ""
            with Watch(d, kind, i):
                try:
                    change(svc)
                except (OSError, ValueError, sqlite3.Error) as e:
                    failed = type(e).__name__
            pub, wrong = after(d, svc, rooms)
            if not wrong and failed and pub != KEYS[old][1]:
                wrong = f"the change reports {failed} although it is done"
            if not wrong and not failed and pub != KEYS[new][1]:
                wrong = "the change reports success although it is not done"
            note(label, step, pub, wrong)
    sealed = base.crypto.nip49_encrypt(KEYS[new][0], "another passphrase")
    for label, passphrase, secret in (("no passphrase", None, None), ("empty passphrase", "", None), ("wrong passphrase", PASS, sealed)):
        d, svc = start(template)
        unlock(svc, folder)
        refused = base.refusal(lambda svc=svc, p=passphrase, s=secret: change(svc, p, s))
        want_refused = secret is not None or FOLDERS[folder] == "linux"
        pub, wrong = after(d, svc, rooms)
        if not wrong and bool(refused) != want_refused:
            wrong = f"refused: {refused or 'no'}"
        note(label, "before the first step", pub, wrong, {KEYS[old if want_refused else new][1]})
    return out


def main():
    if "--run" in sys.argv:
        print(json.dumps(run(sys.argv[sys.argv.index("--run") + 1])))
        return
    check(SV.ChatService is ChatService, "the chat is loaded")
    ps = {f: subprocess.Popen([sys.executable, __file__, "--run", f], stdout=subprocess.PIPE, text=True) for f in FOLDERS}
    for folder, p in ps.items():
        text = p.communicate(timeout=300)[0]
        check(p.returncode == 0, f"{folder}: the trials ran")
        rows = json.loads(text.strip().splitlines()[-1])
        faults = {r[0] for r in rows}
        check(len(faults) == 7 and len(rows) > 20, f"{folder}: every fault was tried ({len(rows)} trials)")
        for fault, step, who, wrong in rows:
            if "--table" in sys.argv:
                print(f"{folder} | {fault} | {step} | {who} | {wrong or 'all rooms open'}")
            if fault == "none":
                check(not wrong, f"{folder}: the change itself ({wrong})")
        for fault in sorted(faults - {"none"}):
            bad = [(s, w) for f, s, _, w in rows if f == fault and w]
            check(not bad, f"{folder}, {fault}: the saved identity opens every room (got {bad[:4]})")
    done("test_chat_identity_faults")


if __name__ == "__main__":
    main()
