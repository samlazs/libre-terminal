"""Messages being written (a part of ChatService): kept in the memory of this program only, never on disk, in a log or on
the network, so that a reload or another tab does not lose them. A draft belongs to one identity and one chat; under another
identity it is not shown, and a page still showing the earlier identity cannot save one.
"""

import threading
import time

from . import constants
from .outbox import OtherIdentity

MAX_DRAFTS = 200
MAX_DRAFT_CHARS = 4 * constants.MAX_CONTENT_BYTES      # longer than a message may be: the page says when to shorten it


class DraftMixin:
    """Needs of the service: _state_lock, _pubkey and _chat_id()."""

    def _init_drafts(self) -> None:
        self._drafts: dict = {}                 # (public key, scope, chat) -> {text, reply_to, updated_at}, oldest first
        self._drafts_lock = threading.Lock()

    def _draft_owner(self, identity: str | None) -> str:
        with self._state_lock:
            me = self._pubkey
        if identity is not None and identity != me:
            raise OtherIdentity()
        return me

    def set_draft(self, scope: str, peer: str, text: str, *, reply_to: str = "", identity: str | None = None) -> None:
        """An empty text removes the draft."""
        key = (self._draft_owner(identity), scope, self._chat_id(scope, peer))
        if len(text) > MAX_DRAFT_CHARS:
            raise ValueError(f"a draft holds at most {MAX_DRAFT_CHARS} characters")
        with self._drafts_lock:
            self._drafts.pop(key, None)
            if text.strip():
                self._drafts[key] = {"text": text, "reply_to": reply_to, "updated_at": int(time.time())}
                while len(self._drafts) > MAX_DRAFTS:
                    del self._drafts[next(iter(self._drafts))]

    def list_drafts(self, identity: str | None = None) -> list[dict]:
        """[{scope, peer, text, reply_to, updated_at}] of the present identity, newest first."""
        me = self._draft_owner(identity)
        with self._drafts_lock:
            return [{"scope": s, "peer": p, **d} for (pk, s, p), d in reversed(self._drafts.items()) if pk == me]

    def _draft_sent(self, scope: str, peer: str, content: str) -> None:
        """A message went out: its draft goes, unless the user has written on since."""
        with self._state_lock:
            key = (self._pubkey, scope, peer)
        with self._drafts_lock:
            if key in self._drafts and self._drafts[key]["text"].strip() == content.strip():
                del self._drafts[key]
