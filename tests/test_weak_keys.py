"""Weak Ed25519 keys are never trusted by verify_signature.

The signature library accepts signatures that anyone can make for a small-order key (R the identity, S zero), so a
caller who passed such a key to verify_signature could be shown a receipt nobody signed. weak_key_reason refuses
those keys, and keys with a small-order part added. weak-keys-vectors.json holds an outside attack's key lists; the
derivation tests below use their own arithmetic, so they don't lean on that file or on the module's code.
"""

import base64
import json
import os
import random

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from agent_referee_client import PUBLIC_KEY, verify_signature, weak_key_reason

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "weak-keys-vectors.json"), encoding="utf-8") as f:
    V = json.load(f)

P = 2**255 - 19
D = (-121665 * pow(121666, P - 2, P)) % P
L = 2**252 + 27742317777372353535851937790883648493
I = pow(2, (P - 1) // 4, P)


def b64(h):
    return base64.b64encode(bytes.fromhex(h)).decode()


# Own arithmetic, affine Edwards coordinates.
def add(p, q):
    (x1, y1), (x2, y2) = p, q
    t = D * x1 * x2 * y1 * y2 % P
    return ((x1 * y2 + x2 * y1) * pow(1 + t, P - 2, P) % P, (y1 * y2 + x1 * x2) * pow(1 - t, P - 2, P) % P)


def mul(n, p):
    q = (0, 1)
    while n:
        if n & 1:
            q = add(q, p)
        p = add(p, p)
        n >>= 1
    return q


def from_y(y, sign):
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    xx = u * pow(v, P - 2, P) % P
    x = pow(xx, (P + 3) // 8, P)
    if x * x % P != xx:
        x = x * I % P
    if x * x % P != xx:
        return None
    if x & 1 != sign:
        x = (P - x) % P
    return (x, y)


def encode(p):
    x, y = p
    return base64.b64encode((y | ((x & 1) << 255)).to_bytes(32, "little")).decode()


def decode(k):
    n = int.from_bytes(base64.b64decode(k), "little")
    return from_y(n & ((1 << 255) - 1), n >> 255)


def test_the_attack_is_refused():
    ident = base64.b64encode(bytes([1]) + bytes(31)).decode()
    sig = base64.b64encode(bytes([1]) + bytes(63)).decode()
    doc = {"payload": {"type": "proof", "claimed": {"text": "nobody signed this"}}, "signature": sig,
           "algorithm": "Ed25519", "public_key": ident}
    assert weak_key_reason(ident) == "a small-order point"
    assert verify_signature(doc, [ident]) is False
    assert verify_signature(doc) is False


def test_the_pinned_key_and_honest_keys_are_sound():
    assert weak_key_reason(PUBLIC_KEY) is None
    assert all(weak_key_reason(b64(h)) is None for h in V["honest"])
    for _ in range(20):
        k = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        assert weak_key_reason(base64.b64encode(k).decode()) is None


def test_the_attack_lists_are_refused():
    expect = {
        "canon_small": {"a small-order point"},
        "small_noncanon": {"a non-canonical encoding"},
        "mixed_noncanon": {"a non-canonical encoding"},
        "offcurve_noncanon": {"a non-canonical encoding"},
        "offcurve": {"not a point on the curve"},
        "mixed": {"a point outside the prime-order subgroup"},
    }
    for group, reasons in expect.items():
        got = {weak_key_reason(b64(h)) for h in V[group]}
        assert got <= reasons, (group, got)


def test_every_forgery_key_is_refused_though_the_library_takes_the_signatures():
    taken = 0
    for f in V["forgeries"]:
        key = bytes.fromhex(f["key"])
        assert weak_key_reason(base64.b64encode(key).decode()) is not None
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(bytes.fromhex(f["sig"]), bytes.fromhex(f["msg"]))
            taken += 1
        except Exception:
            pass
    # Why the key check exists: the library itself takes these signatures (14 of 14 when the attack ran).
    assert taken >= 1


def test_all_eight_small_order_points_derived_here_are_refused():
    rng = random.Random(20261212)
    found = set()
    while len(found) < 8:
        q = from_y(rng.randrange(P), rng.randrange(2))
        if q is None:
            continue
        found.add(encode(mul(L, q)))  # [L]Q leaves only Q's small-order part
    assert all(weak_key_reason(k) == "a small-order point" for k in found)


def test_an_honest_key_plus_a_torsion_point_is_refused():
    rng = random.Random(7)
    t8 = None
    while t8 is None:
        q = from_y(rng.randrange(P), 0)
        if q is not None:
            t = mul(L, q)
            if mul(4, t) != (0, 1):
                t8 = t  # a point of order 8
    for _ in range(5):
        k = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        honest = base64.b64encode(k).decode()
        assert weak_key_reason(honest) is None
        assert weak_key_reason(encode(add(decode(honest), t8))) == "a point outside the prime-order subgroup"


def test_malformed_keys():
    assert weak_key_reason("") is not None
    assert weak_key_reason("not base64!") == "not base64"
    assert weak_key_reason(base64.b64encode(bytes(31)).decode()) == "not 32 bytes"
    assert weak_key_reason(None) == "not a string"
