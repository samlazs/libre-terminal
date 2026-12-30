"""Names that read the same (a part of ChatService).

Anyone may call themselves anything, so a name never proves who someone is. Before the first private message to a person
whose name reads like someone else's, the user is asked once which of them is meant (ConfirmPerson). The answer counts for the
name that was asked about: when it changed in between, the question comes again. It is kept for that person until they
show another name, so a person who takes another person's name, or takes it once more, is asked about again.

Who counts: to a contact, only the other contacts and the owner (a stranger who copies a contact's name must not get in the way
of writing to that contact); to anyone else, every contact, everyone with a private thread, every author seen, and the owner.
Edits, unsends, hellos and room moves are not asked about: they belong to a person already chosen, and they answer nothing.
"""

from . import crypto
from .lookalikes import alike, readings

CONFIRMED_KEY = "dm_confirmed:"         # meta: the name (as name_key) under which this person was confirmed
SHOWN_MAX = 8
ASKED_MAX = 256


def name_key(name: str) -> str:
    """One text for a name as it reads (lookalikes.py). "" for no name."""
    return "\n".join(readings(name)).strip()


class ConfirmPerson(ValueError):
    """Not sent: this person's name reads like that of others (look_alikes: [{pubkey, npub, name, contact, me}])."""

    code = "confirm_person"

    def __init__(self, person: dict, look_alikes: list[dict]):
        super().__init__("Someone else you know uses a name that reads the same. Check that this is the person you mean.")
        self.person, self.look_alikes = person, look_alikes


class PeopleMixin:
    """Needs of the service: store, _state_lock, _pubkey, my_name() and _sql()."""

    def _init_people(self) -> None:
        self._asked: dict[str, str] = {}        # person -> the name (name_key) the last question was about

    def look_alikes(self, peer: str) -> tuple[dict, list[dict]]:
        """(the person, the others whose shown name reads the same)."""
        with self._state_lock:
            me = self._pubkey
        contacts = self.store.get_contacts()
        is_contact = peer in contacts

        def entry(pk, name):
            return {"pubkey": pk, "npub": crypto.nip19_encode("npub", pk), "name": name, "contact": pk in contacts, "me": pk == me}

        profiles = self.store.get_profiles([peer] if is_contact else None)
        names = {pk: p["name"] for pk, p in profiles.items()}
        names.update({pk: c["nickname"] for pk, c in contacts.items() if c["nickname"]})
        names[me] = self.my_name()
        mine = names.get(peer, "")
        if not name_key(mine) or peer == me:
            return entry(peer, mine), []
        same = [entry(pk, n) for pk, n in names.items() if pk and pk != peer and n and alike(n, mine)]
        same.sort(key=lambda e: (not e["me"], not e["contact"], e["pubkey"]))
        return entry(peer, mine), same[:SHOWN_MAX]

    def confirm_person(self, peer: str, confirmed: bool, name: str | None = None) -> None:
        """ConfirmPerson when this person must be confirmed first. confirmed answers the last question, or the one about name
        when the page says which; it is kept, and counts only while the person still shows that name."""
        person, others = self.look_alikes(peer)
        if not others:
            return
        key = name_key(person["name"])
        if self.store.get_meta(CONFIRMED_KEY + peer) == key:
            return
        with self._state_lock:
            about = self._asked.pop(peer, None) if name is None else name_key(name)
            if not confirmed or about != key:
                self._asked[peer] = key
                for old in list(self._asked)[:-ASKED_MAX]:
                    del self._asked[old]
                raise ConfirmPerson(person, others)
        self.store.set_meta(CONFIRMED_KEY + peer, key)

    def _shows_name(self, pubkey: str, name: str) -> None:
        """A name this person gave themselves arrived: an answer given under another one is over."""
        kept = self.store.get_meta(CONFIRMED_KEY + pubkey)
        if kept and kept != name_key(name) and not (self.store.get_contacts([pubkey]).get(pubkey) or {}).get("nickname"):
            self.store.set_meta(CONFIRMED_KEY + pubkey, "")

    def _reads_like_known(self, pubkey: str, name: str) -> bool:
        """name reads like another contact's or the owner's."""
        known = [c["nickname"] for pk, c in self.store.get_contacts().items() if pk != pubkey] + [self.my_name()]
        return any(alike(name, n) for n in known if n)
