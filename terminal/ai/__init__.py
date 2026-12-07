"""Grounded AI analyst workspace (/api/ai/*): providers, audited tools, typed workspaces and the numeric verifier.

Loaded only on the first /api/ai/* request (terminal/server.py imports it lazily). Standard library plus httpx.
"""

import sys


def shutdown_ai() -> None:
    """Cancel every running turn and end its subprocesses (no-op when no turn service was ever loaded)."""
    svc = sys.modules.get(__name__ + ".service")
    if svc is not None:
        svc.shutdown()
