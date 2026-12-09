"""Fixed values of the opt-in Libre Chat (Nostr): default relays, event kinds, size and time limits, retention caps."""

import hashlib

DEFAULT_RELAYS = (
    "wss://relay.primal.net",
    "wss://relay.nostr.com",
    "wss://relay.snort.social",
    "wss://relay.nostr.wirednet.jp",
)
LEGACY_DEFAULT_RELAYS = (
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.snort.social",
    "wss://offchain.pub",
)
MAX_RELAYS = 8
MAX_DM_RELAYS = 3

# Closed rooms (room.py): every room key is derived from this public seed and the room slug (global and named rooms)
# or a random room secret (private rooms), so other Nostr apps and indexers only see opaque wraps. Direct messages mix
# it into their NIP-44 conversation key (dm.py), so only Libre Terminal reads and writes them. Public by design: it is
# not a secret key and is never treated as one.
ROOM_SEED = "ea252e17dd48915b0a6cfb4b0d8f576495272d0505499f45bdd23d5811a8dae6"
GLOBAL_ROOM_SLUG = "global"
GLOBAL_ROOM_NAME = "Global"
PRIVATE_ROOM_INFO = b"libre-terminal/private-room/v1"
DM_KEY_INFO = b"libre-terminal/dm/v1"
INVITE_HRP = "ltroom"                  # private room invite code: bech32 TLV (0 = 32-byte secret, 1 = display name)
CONTACT_HRP = "ltcontact"              # contact card: bech32 TLV (0 = pubkey, 1 = name, 2 = inbox relay, 3 = intro code)
CONTACT_CARD_INFO = b"libre-terminal/contact-card/v1"
CARD_INTRO_BYTES = 8                   # the intro code of a card: derived from the key and the card epoch, never stored
MAX_CARD_NAME_BYTES = 128
DM_STRANGERS = ("requests", "drop", "allow")   # direct messages from people who are not contacts
MAX_REQUEST_THREADS = 50               # message requests kept (newest first), apart from the inbox threads
MAX_REQUEST_MESSAGES = 20              # messages kept per request
DM_CONTROL_TAGS = ("lt-edit", "lt-unsend")     # inside a DM rumor: edit or unsend one of the author's own messages
HELLO_TAG = "lt-hello"                 # inside a DM rumor: "I added you from your card" (+ the card's intro code)
RETENTION_DM_CONTROLS = 2000
# Multi-device sync (sync.py): a gift wrap addressed to the owner's own key, carrying a rumor of KIND_SYNC whose content
# is the bundle (NIP-44 under the self conversation key). Relays see one more DM self-copy, nothing else.
SYNC_TAG = "lt-sync"
SYNC_DEBOUNCE_SEC = 15                 # quiet time after a change before the changed entries go out
SYNC_MAX_DELAY_SEC = 120               # a stream of changes still goes out after this long
SYNC_FULL_EVERY_SEC = 86400            # the whole bundle once a day (a new device backfills 48 h of gift wraps)
SYNC_RETRY_SEC = 60                    # after a publish no relay accepted
SYNC_TICK_SEC = 5.0
SYNC_CHUNK_BYTES = 1400                # bundle bytes per wrap: a wrap stays the size of an ordinary DM self-copy
SYNC_MAX_PAYLOAD_CHARS = 16384         # a received bundle chunk larger than this is refused unread
SYNC_MAX_ENTRIES = 2000                # entries read from one received chunk
SYNC_TOMBSTONE_TTL_SEC = 90 * 86400    # removed entries are remembered (and synced) this long
# Private room owner and rotation (room.py): the owner's signed inner meta event, and the DM tag that moves members
ROOM_META_TAG = "lt-room-meta"         # inside a private room: ["lt-room-meta", owner pubkey], signed by the owner
ROOM_ROTATE_TAG = "lt-room-rotate"     # inside a DM rumor: ["lt-room-rotate", old room id, new invite sealed]
ROOM_ROTATE_INFO = b"libre-terminal/room-rotate/v1"
# Global room posts carry NIP-13 proof of work on the outer wrap (read at call time, so tests can lower it)
GLOBAL_POW_BITS = 16
ROTATE_MAX_PER_OWNER = 4               # rooms one owner may move this device out of (each move keeps the old room read-only)
MAX_ROOMS = 12                         # rooms kept in settings (joined, or left with their history)
MAX_ROOM_NAME_BYTES = 32               # private room display name (UTF-8)
MAX_PROFILE_NAME_CHARS = 64            # the ["name", ...] tag of inner room events and DM rumors
# The global room id: the public key of derive_room(ROOM_SEED, "global") (no kind-40 creation event exists).
GLOBAL_CHANNEL_ID = "9bd1a20d52af3a5619eb360b58c48db2b1ef8da04abb60590d8468e4e1a245ba"
# The id saved by earlier versions; settings carrying it are moved to GLOBAL_CHANNEL_ID.
LEGACY_PLACEHOLDER_CHANNEL_ID = hashlib.sha256(b"libre-terminal/global-room/placeholder/v1").hexdigest()

# Wrapped room events: outer size cap, allowed outer/inner created_at gap, live pre-decrypt caps (per second)
ROOM_MAX_OUTER_BYTES = 16384
ROOM_MAX_TS_SKEW_SEC = 300
ROOM_PRE_DECRYPT_MAX = 60
ROOM_PRE_DECRYPT_WINDOW_SEC = 1.0
DM_PRE_DECRYPT_MAX = 60
DM_PRE_DECRYPT_WINDOW_SEC = 1.0

# Event kinds (no profile, hide, mute or mute-list kind is ever built, published or read)
KIND_DELETE = 5
KIND_SEAL = 13
KIND_DM = 14
KIND_CHANNEL_CREATE = 40
KIND_CHANNEL_META = 41
KIND_CHANNEL_MESSAGE = 42
KIND_GIFT_WRAP = 1059
KIND_RELAY_LIST = 10002
KIND_DM_RELAYS = 10050
KIND_AUTH = 22242
# Never published as such (both ride inside encrypted wraps); picked in the ephemeral range, which relays never store
KIND_SYNC = 21059                      # the rumor of a sync gift wrap
KIND_ROOM_META = 21042                 # an inner room event naming the room's owner

# Kinds whose content is human text bound by MAX_CONTENT_BYTES
TEXT_KINDS = frozenset({KIND_DELETE, KIND_DM, KIND_CHANNEL_MESSAGE})

# Limits on untrusted events
MAX_CONTENT_BYTES = 2000
MAX_EVENT_BYTES = 65536
MAX_TAGS = 32
MAX_TAG_ELEM_BYTES = 512
MAX_FUTURE_SKEW_SEC = 900
MIN_CREATED_AT = 1609459200            # 2021-01-01T00:00:00Z

# Subscriptions resume this far before the last seen created_at (relays deliver out of order)
REQ_LIMIT = 500                        # "limit" of every room and gift-wrap REQ
BACKFILL_MARGIN = 50                   # events past REQ_LIMIT without EOSE before a subscription counts as live
RESUME_OVERLAP_SEC = 600
DM_RESUME_OVERLAP_SEC = 173400         # gift wraps carry created_at randomized up to two days back (NIP-59)
DEDUPE_CACHE_SIZE = 10000
PUBLISH_WAIT_SEC = 4.0

# Local store retention
RETENTION_ROOM = 5000
RETENTION_DM_PER_THREAD = 2000
RETENTION_DM_THREADS = 200
RETENTION_PROFILES = 5000
RETENTION_SOFT_CAP_BYTES = 50 * 1024 * 1024
RETENTION_EVERY = 500
RETENTION_DEFAULTS = {
    "room": RETENTION_ROOM,
    "dm_per_thread": RETENTION_DM_PER_THREAD,
    "dm_threads": RETENTION_DM_THREADS,
    "profiles": RETENTION_PROFILES,
    "soft_cap_bytes": RETENTION_SOFT_CAP_BYTES,
    "every": RETENTION_EVERY,
}
