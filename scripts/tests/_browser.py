"""Shared pieces of the headless-browser checks (test_frontend, test_viewing): the browser lookup and the scripts
that capture a page's errors and report its result into the DOM."""

import os
import shutil
import subprocess
import sys
import re
from pathlib import Path


def find_browser():
    env = os.environ.get("TERMINAL_TEST_BROWSER", "").strip()
    if env:
        return env if Path(env).is_file() else None
    cands = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                      str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")]
    cands += [shutil.which(n) or "" for n in ("msedge", "microsoft-edge", "google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser")]
    cands.append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    cands.append("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
    return next((c for c in cands if c and Path(c).is_file()), None)


def headless(profile, *more):
    """The command that every browser test starts: a window of its own without an account. A normal new profile of Edge signs itself in with
    the Windows account of whoever runs the tests, syncs their browsing data into it, and puts its own page about that in front."""
    return [find_browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--inprivate", "--incognito", "--disable-sync", f"--user-data-dir={profile}", *more]


def browser_version(browser):
    # Windows GUI executables can open a normal window instead of printing --version.
    cmd = (["powershell", "-NoProfile", "-Command",
            "(Get-Item -LiteralPath $env:LT_BROWSER_PATH).VersionInfo.ProductVersion"]
           if sys.platform == "win32" else [browser, "--version"])
    try:
        r = subprocess.run(cmd, env=dict(os.environ, LT_BROWSER_PATH=browser), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Browser version unavailable: {exc}")
        return None
    if not r.returncode and re.search(r"\d+\.\d+\.\d+", r.stdout):
        return Path(browser).name + " " + r.stdout.strip()
    return None


def browser_error(stderr):
    """Why the browser gave no page: the line that ended it, not the crash handler's lines after it."""
    lines = (stderr or "").strip().splitlines()
    fatal = [line for line in lines if ":FATAL:" in line]
    return (fatal or lines[-1:] or ["no message"])[0][:400]


CAPTURE = """
(function () {
  window.addEventListener("error", function (e) { window.__fcError = window.__fcError || ("uncaught " + e.message + " (" + String(e.filename || "").split("/").pop() + ":" + e.lineno + ")"); });
  window.addEventListener("unhandledrejection", function (e) { var r = e && e.reason; window.__fcError = window.__fcError || ("unhandled rejection: " + String(r && r.message || r)); });
  var log = console.log;
  console.log = function (m) { if (/^frontend checks: \\d+ passed$/.test(String(m))) window.__fc = String(m); return log.apply(console, arguments); };
})();
"""
REPORT = """
(function () {
  function emit() {
    if (document.getElementById("frontend-result")) return;
    var out = document.createElement("pre"); out.id = "frontend-result";
    out.textContent = window.__fcError ? "FRONTEND FAILED: " + window.__fcError : (window.__fc || "FRONTEND FAILED: no result");
    document.body.appendChild(out);
    var notes = document.createElement("pre"); notes.id = "frontend-notes";
    notes.textContent = (window.__fcNotes || []).join(" | ");
    document.body.appendChild(notes);
  }
  var p = window.__fcPromise;
  if (p && typeof p.then === "function") {
    p.then(function () { setTimeout(emit, 0); }, function (e) {
      window.__fcError = window.__fcError || String(e && e.message || e);
      setTimeout(emit, 0);
    });
  } else {
    emit();
  }
})();
"""
