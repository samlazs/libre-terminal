"""Names that read the same (a part of ChatService).

Anyone may call themselves anything, so a name never proves who someone is. Before the first private message to a person
whose name reads like someone else's, the user is asked once which of them is meant (ConfirmPerson); the answer is kept for that
person and that name, so a person who takes another person's name later is asked about again.

Who counts: to a contact, only the other contacts and the owner (a stranger who copies a contact's name must not get in the way
of writing to that contact); to anyone else, every contact, everyone with a private thread, every author seen, and the owner.
Edits, unsends, hellos and room moves are not asked about: they belong to a person already chosen.
"""

import functools

from . import blocklist, crypto

CONFIRMED_KEY = "dm_confirmed:"         # meta: the name (as name_key) under which this person was confirmed
SHOWN_MAX = 8
_SAME = str.maketrans({"1": "l", "i": "l", "|": "l", "!": "l", "0": "o", "5": "s", "$": "s"})


@functools.lru_cache(maxsize=8192)
def name_key(name: str) -> str:
    """What a name looks like: letters of other alphabets, accents, case, spaces and signs folded. "" for no name."""
    seen = blocklist._fold(name).translate(_SAME)
    key = "".join(ch for ch in seen if ch.isalnum()).replace("rn", "m").replace("vv", "w")
    return key or "".join(name.split())             # signs only: compared as they are


class ConfirmPerson(ValueError):
    """Not sent: this person's name reads like that of others (look_alikes: [{pubkey, npub, name, contact, me}])."""

    code = "confirm_person"

    def __init__(self, person: dict, look_alikes: list[dict]):
        super().__init__("Someone else you know uses a name that reads the same. Check that this is the person you mean.")
        self.person, self.look_alikes = person, look_alikes


class PeopleMixin:
    """Needs of the service: store, _state_lock, _pubkey, my_name() and _sql()."""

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
        key = name_key(mine)
        if not key or peer == me:
            return entry(peer, mine), []
        same = [entry(pk, n) for pk, n in names.items() if pk and pk != peer and n and name_key(n) == key]
        same.sort(key=lambda e: (not e["me"], not e["contact"], e["pubkey"]))
        return entry(peer, mine), same[:SHOWN_MAX]

    def confirm_person(self, peer: str, confirmed: bool) -> None:
        """ConfirmPerson when this person must be confirmed first; with confirmed the answer is kept."""
        person, others = self.look_alikes(peer)
        if not others:
            return
        key = name_key(person["name"])
        if self.store.get_meta(CONFIRMED_KEY + peer) == key:
            return
        if not confirmed:
            raise ConfirmPerson(person, others)
        self.store.set_meta(CONFIRMED_KEY + peer, key)

    def _reads_like_known(self, pubkey: str, name: str) -> bool:
        """name reads like another contact's or the owner's."""
        taken = {name_key(c["nickname"]) for pk, c in self.store.get_contacts().items() if pk != pubkey}
        return name_key(name) in taken | {name_key(self.my_name())} - {""}


