"""Cryptographic core for the opt-in Libre Chat (Nostr): a pure library, no networking and no server wiring.

- BIP-340 Schnorr signatures over secp256k1 (key generation, x-only public keys, sign, verify)
- NIP-01 event serialization and event id
- NIP-44 v2 encrypted payloads (conversation key, message keys, padding, encrypt, decrypt)
- NIP-19 bech32 entities (npub, nsec, note, nprofile, nevent)
- NIP-49 password-encrypted secret keys (ncryptsec: scrypt + XChaCha20-Poly1305)

Scalar multiplications on secret data go through OpenSSL (the `cryptography` package); signature verification works on
public data only and uses plain Python integer arithmetic. Error messages never carry key material or passwords.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import struct
import threading
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

__all__ = [
    "generate_secret_key", "get_public_key", "schnorr_sign", "schnorr_verify",
    "serialize_event", "compute_event_id",
    "nip44_conversation_key", "nip44_get_message_keys", "nip44_calc_padded_len", "nip44_pad", "nip44_unpad",
    "nip44_encrypt", "nip44_decrypt",
    "hkdf_extract", "hkdf_expand", "derive_secp256k1_key",
    "nip19_encode", "nip19_decode",
    "hchacha20", "nip49_encrypt", "nip49_decrypt",
]

# ---------------------------------------------------------------------------------------------------------------
# secp256k1
# ---------------------------------------------------------------------------------------------------------------
_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
_CURVE = ec.SECP256K1()


def _secret_scalar(sk) -> int:
    """32-byte secret key -> integer in [1, n-1]; ValueError (without the key) otherwise."""
    if not isinstance(sk, (bytes, bytearray)) or len(sk) != 32:
        raise ValueError("secret key must be 32 bytes")
    d = int.from_bytes(sk, "big")
    if not 0 < d < _N:
        raise ValueError("secret key out of range")
    return d


def _mul_g(d: int) -> tuple[int, int]:
    """d*G through OpenSSL; d must already be in [1, n-1]."""
    nums = ec.derive_private_key(d, _CURVE).public_key().public_numbers()
    return nums.x, nums.y


def _tagged_hash(tag: str, msg: bytes) -> bytes:
    t = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(t + t + msg).digest()


def _lift_x(x: int):
    """BIP-340 lift_x: the point with x-coordinate x and even y, or None."""
    if x >= _P:
        return None
    c = (pow(x, 3, _P) + 7) % _P
    y = pow(c, (_P + 1) // 4, _P)
    if y * y % _P != c:
        return None
    return x, (y if y % 2 == 0 else _P - y)


# Jacobian coordinates (X, Y, Z) with x = X/Z^2, y = Y/Z^3; Z == 0 is the point at infinity.
_INF = (1, 1, 0)


def _jdouble(p1):
    x1, y1, z1 = p1
    if z1 == 0 or y1 == 0:
        return _INF
    yy = y1 * y1 % _P
    s = 4 * x1 * yy % _P
    m = 3 * x1 * x1 % _P
    x3 = (m * m - 2 * s) % _P
    y3 = (m * (s - x3) - 8 * yy * yy) % _P
    z3 = 2 * y1 * z1 % _P
    return x3, y3, z3


def _jadd(p1, p2):
    if p1[2] == 0:
        return p2
    if p2[2] == 0:
        return p1
    x1, y1, z1 = p1
    x2, y2, z2 = p2
    z1z1, z2z2 = z1 * z1 % _P, z2 * z2 % _P
    u1, u2 = x1 * z2z2 % _P, x2 * z1z1 % _P
    s1, s2 = y1 * z2 * z2z2 % _P, y2 * z1 * z1z1 % _P
    if u1 == u2:
        return _jdouble(p1) if s1 == s2 else _INF
    h, r = (u2 - u1) % _P, (s2 - s1) % _P
    hh = h * h % _P
    hhh = h * hh % _P
    v = u1 * hh % _P
    x3 = (r * r - hhh - 2 * v) % _P
    y3 = (r * (v - x3) - s1 * hhh) % _P
    z3 = h * z1 * z2 % _P
    return x3, y3, z3


def _jmul2(a: int, pa, b: int, pb):
    """a*PA + b*PB (Shamir's trick), Jacobian in, Jacobian out. Public data only (not constant time)."""
    pab = _jadd(pa, pb)
    acc = _INF
    for i in range(max(a.bit_length(), b.bit_length()) - 1, -1, -1):
        acc = _jdouble(acc)
        bits = ((a >> i) & 1, (b >> i) & 1)
        if bits == (1, 1):
            acc = _jadd(acc, pab)
        elif bits == (1, 0):
            acc = _jadd(acc, pa)
        elif bits == (0, 1):
            acc = _jadd(acc, pb)
    return acc


def _to_affine(pt):
    x, y, z = pt
    if z == 0:
        return None
    zi = pow(z, -1, _P)
    zi2 = zi * zi % _P
    return x * zi2 % _P, y * zi2 * zi % _P


# ---------------------------------------------------------------------------------------------------------------
# Keys and BIP-340 Schnorr signatures
# ---------------------------------------------------------------------------------------------------------------
def generate_secret_key() -> bytes:
    """A fresh 32-byte secret key from the OS CSPRNG, in [1, n-1]."""
    while True:
        sk = os.urandom(32)
        if 0 < int.from_bytes(sk, "big") < _N:
            return sk


def get_public_key(sk: bytes) -> bytes:
    """BIP-340 x-only public key (32 bytes) for a 32-byte secret key."""
    x, _ = _mul_g(_secret_scalar(sk))
    return x.to_bytes(32, "big")


def schnorr_sign(msg32: bytes, sk: bytes, aux_rand: bytes | None = None) -> bytes:
    """BIP-340 signature (64 bytes). aux_rand: 32 bytes, fresh random when omitted. The message may be any length
    (BIP-340); Nostr signs the 32-byte event id."""
    if not isinstance(msg32, (bytes, bytearray)):
        raise ValueError("message must be bytes")
    msg = bytes(msg32)
    d0 = _secret_scalar(sk)
    if aux_rand is None:
        aux_rand = os.urandom(32)
    if not isinstance(aux_rand, (bytes, bytearray)) or len(aux_rand) != 32:
        raise ValueError("aux_rand must be 32 bytes")
    px, py = _mul_g(d0)
    d = d0 if py % 2 == 0 else _N - d0
    pbytes = px.to_bytes(32, "big")
    t = (d ^ int.from_bytes(_tagged_hash("BIP0340/aux", bytes(aux_rand)), "big")).to_bytes(32, "big")
    k0 = int.from_bytes(_tagged_hash("BIP0340/nonce", t + pbytes + msg), "big") % _N
    if k0 == 0:  # probability ~2^-256
        raise ValueError("signing failed, retry with other aux_rand")
    rx, ry = _mul_g(k0)
    k = k0 if ry % 2 == 0 else _N - k0
    rbytes = rx.to_bytes(32, "big")
    e = int.from_bytes(_tagged_hash("BIP0340/challenge", rbytes + pbytes + msg), "big") % _N
    sig = rbytes + ((k + e * d) % _N).to_bytes(32, "big")
    if not schnorr_verify(msg, pbytes, sig):  # BIP-340 recommends checking the result before releasing it
        raise ValueError("signature self-check failed")
    return sig


def schnorr_verify(msg32: bytes, pubkey32: bytes, sig64: bytes) -> bool:
    """BIP-340 verification. Returns False (never raises) on any malformed input."""
    try:
        if not (isinstance(msg32, (bytes, bytearray)) and isinstance(pubkey32, (bytes, bytearray))
                and isinstance(sig64, (bytes, bytearray)) and len(pubkey32) == 32 and len(sig64) == 64):
            return False
        pt = _lift_x(int.from_bytes(pubkey32, "big"))
        if pt is None:
            return False
        r = int.from_bytes(sig64[:32], "big")
        s = int.from_bytes(sig64[32:], "big")
        if r >= _P or s >= _N:
            return False
        e = int.from_bytes(_tagged_hash("BIP0340/challenge", bytes(sig64[:32]) + bytes(pubkey32) + bytes(msg32)),
                           "big") % _N
        # R = s*G - e*P = s*G + e*(-P)
        rr = _to_affine(_jmul2(s, (_GX, _GY, 1), e, (pt[0], _P - pt[1], 1)))
        return rr is not None and rr[1] % 2 == 0 and rr[0] == r
    except Exception:  # verification must never raise
        return False


# ---------------------------------------------------------------------------------------------------------------
# NIP-01
# ---------------------------------------------------------------------------------------------------------------
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def serialize_event(pubkey_hex: str, created_at: int, kind: int, tags: list, content: str) -> str:
    """NIP-01 canonical serialization `[0,pubkey,created_at,kind,tags,content]`: no whitespace, UTF-8, non-ASCII and
    "/" verbatim, \\n \\" \\\\ \\r \\t \\b \\f escaped. Other C0 controls (invalid raw in JSON) become \\u00XX, as
    JSON.stringify writes them."""
    if not isinstance(pubkey_hex, str) or not _HEX64.fullmatch(pubkey_hex):
        raise ValueError("pubkey must be 64 lowercase hex characters")
    if not _is_int(created_at) or not _is_int(kind):
        raise TypeError("created_at and kind must be integers")
    if created_at < 0:
        raise ValueError("created_at must be non-negative")
    if not 0 <= kind <= 65535:
        raise ValueError("kind must be within 0..65535")
    if not isinstance(tags, list) or not all(isinstance(t, list) and all(isinstance(x, str) for x in t) for t in tags):
        raise TypeError("tags must be a list of lists of strings")
    if not isinstance(content, str):
        raise TypeError("content must be a string")
    return json.dumps([0, pubkey_hex, created_at, kind, tags, content], ensure_ascii=False, separators=(",", ":"))


def compute_event_id(pubkey_hex: str, created_at: int, kind: int, tags: list, content: str) -> str:
    """NIP-01 event id: lowercase hex sha256 of the UTF-8 serialized event."""
    ser = serialize_event(pubkey_hex, created_at, kind, tags, content)
    try:
        raw = ser.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("event text is not valid Unicode (lone surrogate)") from None
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# NIP-44 v2
# ---------------------------------------------------------------------------------------------------------------
NIP44_MAX_PLAINTEXT = 65535               # cap for encryption (u16 prefix only, as in the published vectors)
NIP44_MAX_DECRYPT_PLAINTEXT = 1 << 20     # extended-prefix payloads are read up to this size
_EXT_THRESHOLD = 65536


def _b64len(n: int) -> int:
    return 4 * ((n + 2) // 3)


NIP44_MAX_PAYLOAD_LEN = _b64len(65 + 6 + NIP44_MAX_DECRYPT_PLAINTEXT)   # base64 length refused before decoding


def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    """RFC 5869 HKDF-Extract with SHA-256."""
    return hmac.new(bytes(salt), bytes(ikm), hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    """RFC 5869 HKDF-Expand with SHA-256 (length up to 255 * 32 bytes)."""
    if not _is_int(length) or not 0 < length <= 255 * 32:
        raise ValueError("invalid HKDF length")
    out, t, i = b"", b"", 1
    while len(out) < length:
        t = hmac.new(bytes(prk), t + bytes(info) + bytes([i]), hashlib.sha256).digest()
        out += t
        i += 1
    return out[:length]


_hkdf_extract = hkdf_extract
_hkdf_expand = hkdf_expand


def derive_secp256k1_key(ikm: bytes, info: bytes, *, salt: bytes = b"") -> bytes:
    """A deterministic 32-byte secret key in [1, n-1]: HKDF-SHA256(salt, ikm), expanded with info + one counter byte
    (0..255); the first candidate inside the curve order wins. Error messages never carry key material."""
    if not isinstance(ikm, (bytes, bytearray)) or not ikm:
        raise ValueError("key material must be non-empty bytes")
    if not isinstance(info, (bytes, bytearray)) or not isinstance(salt, (bytes, bytearray)):
        raise ValueError("info and salt must be bytes")
    prk = hkdf_extract(bytes(salt), bytes(ikm))
    for ctr in range(256):
        cand = hkdf_expand(prk, bytes(info) + bytes([ctr]), 32)
        if 0 < int.from_bytes(cand, "big") < _N:
            return cand
    raise ValueError("no key could be derived")  # pragma: no cover - probability ~2^-32768


def nip44_conversation_key(sk: bytes, peer_pubkey: bytes) -> bytes:
    """HKDF-extract(salt="nip44-v2", IKM=x(sk * P_peer)); symmetric between the two parties."""
    d = _secret_scalar(sk)
    if not isinstance(peer_pubkey, (bytes, bytearray)) or len(peer_pubkey) != 32:
        raise ValueError("public key must be 32 bytes")
    if int.from_bytes(peer_pubkey, "big") >= _P:
        raise ValueError("invalid public key")
    try:
        peer = ec.EllipticCurvePublicKey.from_encoded_point(_CURVE, b"\x02" + bytes(peer_pubkey))
        shared_x = ec.derive_private_key(d, _CURVE).exchange(ec.ECDH(), peer)
    except Exception:
        raise ValueError("invalid public key") from None
    return _hkdf_extract(b"nip44-v2", shared_x)


def nip44_get_message_keys(conv_key: bytes, nonce: bytes) -> tuple[bytes, bytes, bytes]:
    """(chacha_key 32, chacha_nonce 12, hmac_key 32) from HKDF-expand(conversation_key, info=nonce, L=76)."""
    if not isinstance(conv_key, (bytes, bytearray)) or len(conv_key) != 32:
        raise ValueError("conversation key must be 32 bytes")
    if not isinstance(nonce, (bytes, bytearray)) or len(nonce) != 32:
        raise ValueError("nonce must be 32 bytes")
    keys = _hkdf_expand(bytes(conv_key), bytes(nonce), 76)
    return keys[0:32], keys[32:44], keys[44:76]


def nip44_calc_padded_len(unpadded_len: int) -> int:
    if not _is_int(unpadded_len) or unpadded_len < 1:
        raise ValueError("length must be a positive integer")
    if unpadded_len <= 32:
        return 32
    next_power = 1 << (unpadded_len - 1).bit_length()
    chunk = 32 if next_power <= 256 else next_power // 8
    return chunk * ((unpadded_len - 1) // chunk + 1)


def _pad(plaintext: str, max_plaintext: int) -> bytes:
    if not isinstance(plaintext, str):
        raise TypeError("plaintext must be a string")
    raw = plaintext.encode("utf-8")
    n = len(raw)
    if n < 1 or n > max_plaintext or n > 0xFFFFFFFF:
        raise ValueError("invalid plaintext length")
    prefix = b"\x00\x00" + struct.pack(">I", n) if n >= _EXT_THRESHOLD else struct.pack(">H", n)
    return prefix + raw + bytes(nip44_calc_padded_len(n) - n)


def nip44_pad(plaintext: str) -> bytes:
    """UTF-8 plaintext (1..65535 bytes) -> u16 big-endian length prefix + plaintext + zero padding."""
    return _pad(plaintext, NIP44_MAX_PLAINTEXT)


def nip44_unpad(padded: bytes) -> str:
    """Inverse of nip44_pad; also reads the extended 6-byte prefix (00 00 + u32) for lengths >= 65536."""
    if not isinstance(padded, (bytes, bytearray)) or len(padded) < 2:
        raise ValueError("invalid padding")
    first = int.from_bytes(padded[0:2], "big")
    if first == 0:
        if len(padded) < 6:
            raise ValueError("invalid padding")
        n = int.from_bytes(padded[2:6], "big")
        if n < _EXT_THRESHOLD:
            raise ValueError("invalid padding")
        start = 6
    else:
        n, start = first, 2
    raw = bytes(padded[start:start + n])
    if n == 0 or len(raw) != n or len(padded) != start + nip44_calc_padded_len(n):
        raise ValueError("invalid padding")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("plaintext is not valid UTF-8") from None


def _chacha20(key: bytes, nonce12: bytes, data: bytes) -> bytes:
    # cryptography's ChaCha20 nonce is 16 bytes: 4-byte little-endian block counter (0) + the 12-byte nonce
    return Cipher(algorithms.ChaCha20(key, b"\x00\x00\x00\x00" + nonce12), mode=None).encryptor().update(data)


def _nip44_encrypt(plaintext: str, conv_key: bytes, nonce: bytes | None, max_plaintext: int) -> str:
    if nonce is None:
        nonce = os.urandom(32)
    chacha_key, chacha_nonce, hmac_key = nip44_get_message_keys(conv_key, nonce)
    ciphertext = _chacha20(chacha_key, chacha_nonce, _pad(plaintext, max_plaintext))
    mac = hmac.new(hmac_key, bytes(nonce) + ciphertext, hashlib.sha256).digest()
    return base64.b64encode(b"\x02" + bytes(nonce) + ciphertext + mac).decode("ascii")


def nip44_encrypt(plaintext: str, conv_key: bytes, nonce: bytes | None = None) -> str:
    """NIP-44 v2 payload (base64). nonce: 32 bytes, fresh random when omitted (never reuse one)."""
    return _nip44_encrypt(plaintext, conv_key, nonce, NIP44_MAX_PLAINTEXT)


def nip44_decrypt(payload: str, conv_key: bytes) -> str:
    """Decrypt a NIP-44 v2 payload. The MAC is checked (constant time) before any decryption."""
    if not isinstance(payload, str):
        raise ValueError("payload must be a string")
    plen = len(payload)
    if plen == 0 or payload[0] == "#":
        raise ValueError("unknown encryption version")
    if plen < 132 or plen > NIP44_MAX_PAYLOAD_LEN:
        raise ValueError("invalid payload size")
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base64") from None
    if len(data) < 99:
        raise ValueError("invalid data size")
    if data[0] != 2:
        raise ValueError("unknown encryption version")
    nonce, ciphertext, mac = data[1:33], data[33:-32], data[-32:]
    chacha_key, chacha_nonce, hmac_key = nip44_get_message_keys(conv_key, nonce)
    expected = hmac.new(hmac_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, mac):
        raise ValueError("invalid MAC")
    return nip44_unpad(_chacha20(chacha_key, chacha_nonce, ciphertext))


# ---------------------------------------------------------------------------------------------------------------
# Bech32 (BIP-173, not bech32m) and NIP-19
# ---------------------------------------------------------------------------------------------------------------
_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_CHARSET_MAP = {ch: i for i, ch in enumerate(_CHARSET)}
_BECH32_CONST = 1
_MAX_BECH32_LEN = 5000      # NIP-19 limit (the BIP-173 90-character limit does not hold for TLV entities)


def _polymod(values) -> int:
    gen = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            if (top >> i) & 1:
                chk ^= gen[i]
    return chk


def _hrp_expand(hrp: str) -> list[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data, frombits: int, tobits: int, pad: bool) -> list[int]:
    acc = bits = 0
    out = []
    maxv = (1 << tobits) - 1
    for value in data:
        if value < 0 or value >> frombits:
            raise ValueError("invalid bech32 data")
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            out.append((acc >> bits) & maxv)
    if pad:
        if bits:
            out.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        raise ValueError("invalid bech32 padding")
    return out


def _bech32_encode_words(hrp: str, words, _const: int = _BECH32_CONST) -> str:
    words = list(words)
    pm = _polymod(_hrp_expand(hrp) + words + [0] * 6) ^ _const
    checksum = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    out = hrp + "1" + "".join(_CHARSET[w] for w in words + checksum)
    if len(out) > _MAX_BECH32_LEN:
        raise ValueError("bech32 string too long")
    return out


def _bech32_encode(hrp: str, data: bytes, _const: int = _BECH32_CONST) -> str:
    return _bech32_encode_words(hrp, _convertbits(data, 8, 5, True), _const)


def _bech32_decode(bech: str) -> tuple[str, list[int]]:
    """-> (hrp, 5-bit words without the checksum). Messages never echo the input (it may be a secret)."""
    if not isinstance(bech, str) or len(bech) > _MAX_BECH32_LEN:
        raise ValueError("invalid bech32 string")
    if any(ord(ch) < 33 or ord(ch) > 126 for ch in bech):
        raise ValueError("invalid bech32 character")
    if bech.lower() != bech and bech.upper() != bech:
        raise ValueError("mixed-case bech32 string")
    bech = bech.lower()
    pos = bech.rfind("1")
    if pos < 1 or pos + 7 > len(bech):
        raise ValueError("invalid bech32 separator position")
    hrp = bech[:pos]
    try:
        words = [_CHARSET_MAP[ch] for ch in bech[pos + 1:]]
    except KeyError:
        raise ValueError("invalid bech32 character") from None
    if _polymod(_hrp_expand(hrp) + words) != _BECH32_CONST:
        raise ValueError("invalid bech32 checksum")
    return hrp, words[:-6]


def _bech32_decode_bytes(bech: str) -> tuple[str, bytes]:
    hrp, words = _bech32_decode(bech)
    return hrp, bytes(_convertbits(words, 5, 8, False))


def _bytes32(value, what: str) -> bytes:
    if isinstance(value, (bytes, bytearray)) and len(value) == 32:
        return bytes(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value):
        return bytes.fromhex(value)
    raise ValueError(f"{what} must be 32 bytes or 64 hex characters")


def _tlv(t: int, v: bytes) -> bytes:
    if len(v) > 255:
        raise ValueError("TLV value longer than 255 bytes")
    return bytes([t, len(v)]) + v


def nip19_encode(hrp: str, data) -> str:
    """npub / nsec / note: data = 32 bytes or 64 hex characters.
    nprofile: data = {"pubkey": 32 bytes|hex, "relays": [str, ...]}.
    nevent: data = {"id": 32 bytes|hex, "relays": [str, ...], "author": 32 bytes|hex|None, "kind": int|None}."""
    if hrp in ("npub", "nsec", "note"):
        return _bech32_encode(hrp, _bytes32(data, hrp))
    if hrp not in ("nprofile", "nevent") or not isinstance(data, dict):
        raise ValueError("unsupported NIP-19 prefix or data")
    special = data.get("pubkey") if hrp == "nprofile" else data.get("id")
    out = _tlv(0, _bytes32(special, "pubkey" if hrp == "nprofile" else "id"))
    relays = data.get("relays") or []
    if not isinstance(relays, list) or not all(isinstance(r, str) for r in relays):
        raise ValueError("relays must be a list of strings")
    for r in relays:
        out += _tlv(1, r.encode("utf-8"))
    if hrp == "nevent":
        if data.get("author") is not None:
            out += _tlv(2, _bytes32(data["author"], "author"))
        kind = data.get("kind")
        if kind is not None:
            if not _is_int(kind) or not 0 <= kind <= 0xFFFFFFFF:
                raise ValueError("kind must be a 32-bit unsigned integer")
            out += _tlv(3, struct.pack(">I", kind))
    return _bech32_encode(hrp, out)


def _parse_tlv(raw: bytes) -> dict[int, list[bytes]]:
    out: dict[int, list[bytes]] = {}
    i = 0
    while i < len(raw):
        if i + 2 > len(raw):
            raise ValueError("truncated TLV")
        t, ln = raw[i], raw[i + 1]
        if i + 2 + ln > len(raw):
            raise ValueError("truncated TLV")
        out.setdefault(t, []).append(raw[i + 2:i + 2 + ln])
        i += 2 + ln
    return out


def nip19_decode(bech: str) -> tuple[str, object]:
    """-> (prefix, value). npub/nsec/note: 32 raw bytes. nprofile: {"pubkey": hex, "relays": [...]}. nevent:
    {"id": hex, "relays": [...], "author": hex|None, "kind": int|None}. Unknown TLV types are ignored."""
    hrp, raw = _bech32_decode_bytes(bech)
    if hrp in ("npub", "nsec", "note"):
        if len(raw) != 32:
            raise ValueError(f"{hrp} must hold 32 bytes")
        return hrp, raw
    if hrp not in ("nprofile", "nevent"):
        raise ValueError("unsupported NIP-19 prefix")
    tlv = _parse_tlv(raw)
    special = tlv.get(0, [b""])[0]
    if len(special) != 32:
        raise ValueError(f"{hrp} needs a 32-byte special TLV")
    try:
        relays = [r.decode("utf-8") for r in tlv.get(1, [])]
    except UnicodeDecodeError:
        raise ValueError("relay is not valid UTF-8") from None
    if hrp == "nprofile":
        return hrp, {"pubkey": special.hex(), "relays": relays}
    author = tlv.get(2, [None])[0]
    if author is not None and len(author) != 32:
        raise ValueError("nevent author must be 32 bytes")
    kind = tlv.get(3, [None])[0]
    if kind is not None and len(kind) != 4:
        raise ValueError("nevent kind must be 4 bytes")
    return hrp, {"id": special.hex(), "relays": relays, "author": author.hex() if author is not None else None,
                 "kind": int.from_bytes(kind, "big") if kind is not None else None}


# ---------------------------------------------------------------------------------------------------------------
# HChaCha20, XChaCha20-Poly1305 and NIP-49
# ---------------------------------------------------------------------------------------------------------------
_M32 = 0xFFFFFFFF


def _qr(s: list[int], a: int, b: int, c: int, d: int) -> None:
    s[a] = (s[a] + s[b]) & _M32
    s[d] ^= s[a]
    s[d] = ((s[d] << 16) | (s[d] >> 16)) & _M32
    s[c] = (s[c] + s[d]) & _M32
    s[b] ^= s[c]
    s[b] = ((s[b] << 12) | (s[b] >> 20)) & _M32
    s[a] = (s[a] + s[b]) & _M32
    s[d] ^= s[a]
    s[d] = ((s[d] << 8) | (s[d] >> 24)) & _M32
    s[c] = (s[c] + s[d]) & _M32
    s[b] ^= s[c]
    s[b] = ((s[b] << 7) | (s[b] >> 25)) & _M32


def hchacha20(key32: bytes, nonce16: bytes) -> bytes:
    """HChaCha20 subkey derivation (draft-irtf-cfrg-xchacha section 2.2)."""
    if not isinstance(key32, (bytes, bytearray)) or len(key32) != 32:
        raise ValueError("key must be 32 bytes")
    if not isinstance(nonce16, (bytes, bytearray)) or len(nonce16) != 16:
        raise ValueError("nonce must be 16 bytes")
    s = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574, *struct.unpack("<8I", key32), *struct.unpack("<4I", nonce16)]
    for _ in range(10):
        _qr(s, 0, 4, 8, 12)
        _qr(s, 1, 5, 9, 13)
        _qr(s, 2, 6, 10, 14)
        _qr(s, 3, 7, 11, 15)
        _qr(s, 0, 5, 10, 15)
        _qr(s, 1, 6, 11, 12)
        _qr(s, 2, 7, 8, 13)
        _qr(s, 3, 4, 9, 14)
    return struct.pack("<8I", *s[0:4], *s[12:16])


def _xchacha_aead(key: bytes, nonce24: bytes) -> tuple[ChaCha20Poly1305, bytes]:
    return ChaCha20Poly1305(hchacha20(key, nonce24[:16])), b"\x00\x00\x00\x00" + nonce24[16:]


_NIP49_MIN_LOG_N, _NIP49_MAX_LOG_N = 1, 20   # 2^20 rounds already need 1 GiB
NIP49_ASK_LOG_N = 18                         # above it (256 MiB) a password is only checked when that was allowed
_ONE_CHECK = threading.Lock()                # one password check at a time in this program


class NeedsMemory(ValueError):
    """An ncryptsec whose password check takes more memory than is used unasked; nothing was tried."""

    code = "needs_memory"

    def __init__(self, log_n: int):
        self.megabytes = 1 << (log_n - 10)
        size = f"{self.megabytes // 1024} GB" if self.megabytes >= 1024 else f"{self.megabytes} MB"
        super().__init__(f"This backup needs about {size} of memory to check its password.")


def _nip49_key(password: str, salt: bytes, log_n: int) -> bytes:
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    if not _is_int(log_n) or not _NIP49_MIN_LOG_N <= log_n <= _NIP49_MAX_LOG_N:
        raise ValueError(f"log_n must be within {_NIP49_MIN_LOG_N}..{_NIP49_MAX_LOG_N}")
    n = 1 << log_n
    pw = unicodedata.normalize("NFKC", password).encode("utf-8")
    with _ONE_CHECK:
        return hashlib.scrypt(pw, salt=salt, n=n, r=8, p=1, maxmem=1024 * (n + 64), dklen=32)


def nip49_encrypt(sk: bytes, password: str, log_n: int = 16, key_security: int = 0x01,
                  salt: bytes | None = None, nonce: bytes | None = None) -> str:
    """ncryptsec bech32 string: version 0x02, log_n, 16-byte salt, 24-byte nonce, key-security byte (also the AEAD
    associated data), XChaCha20-Poly1305 ciphertext of the 32-byte secret key."""
    _secret_scalar(sk)
    if not _is_int(key_security) or key_security not in (0, 1, 2):
        raise ValueError("key_security must be 0, 1 or 2")
    salt = os.urandom(16) if salt is None else salt
    nonce = os.urandom(24) if nonce is None else nonce
    if not isinstance(salt, (bytes, bytearray)) or len(salt) != 16:
        raise ValueError("salt must be 16 bytes")
    if not isinstance(nonce, (bytes, bytearray)) or len(nonce) != 24:
        raise ValueError("nonce must be 24 bytes")
    key = _nip49_key(password, bytes(salt), log_n)
    ad = bytes([key_security])
    aead, n12 = _xchacha_aead(key, bytes(nonce))
    ct = aead.encrypt(n12, bytes(sk), ad)
    return _bech32_encode("ncryptsec", bytes([0x02, log_n]) + bytes(salt) + bytes(nonce) + ad + ct)


def nip49_decrypt(ncryptsec: str, password: str, *, much_memory: bool = False) -> tuple[bytes, int]:
    """-> (32-byte secret key, key-security byte). ValueError on a wrong password or malformed input; NeedsMemory above
    NIP49_ASK_LOG_N without much_memory. Everything the text says is looked at before memory is taken."""
    hrp, data = _bech32_decode_bytes(ncryptsec)
    if hrp != "ncryptsec" or len(data) != 91:
        raise ValueError("not an ncryptsec string")
    if data[0] != 0x02:
        raise ValueError("unsupported ncryptsec version")
    log_n, salt, nonce, ad, ct = data[1], data[2:18], data[18:42], data[42:43], data[43:]
    if ad[0] not in (0, 1, 2):
        raise ValueError("unknown key-security byte")
    if NIP49_ASK_LOG_N < log_n <= _NIP49_MAX_LOG_N and not much_memory:
        raise NeedsMemory(log_n)
    key = _nip49_key(password, salt, log_n)
    aead, n12 = _xchacha_aead(key, nonce)
    try:
        sk = aead.decrypt(n12, ct, ad)
    except InvalidTag:
        raise ValueError("ncryptsec: wrong password or corrupted data") from None
    _secret_scalar(sk)
    return sk, ad[0]
