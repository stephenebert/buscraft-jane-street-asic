"""Independent role selection and held-out application bytes for the receive trial."""
from datetime import datetime
from hashlib import sha256

GENESIS = 1692803367
PERIOD = 3
LEAD = 90


def round_after(timestamp):
    epoch = int(datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp())
    return 1 + (epoch + LEAD - GENESIS + PERIOD - 1) // PERIOD


def role_sample(seed, ids):
    if len(seed) != 32 or len(set(ids)) != len(ids) or len(ids) < 8:
        raise ValueError("expected a 32-byte seed and unique eligible IDs")
    def order(role):
        key = b"buscraft-rx8/role/v1\0" + seed + role.encode("ascii")
        return sha256(key).digest(), role
    return sorted(ids, key=order)[:8]


def case_bytes(seed, role, projection=lambda x: x):
    """Four distinct projected input values, in wire order: good, good, bad, good."""
    if len(seed) != 32:
        raise ValueError("expected 32-byte input seed")
    prefix = b"buscraft-rx8/input/v1\0" + seed + role.encode("ascii") + b"\0"
    values = []
    seen = set()
    for index in range(65536):
        digest = sha256(prefix + index.to_bytes(2, "big")).digest()
        for x in digest:
            if projection(x) not in seen:
                values.append(x)
                seen.add(projection(x))
                if len(values) == 4:
                    return values
    raise ValueError("projection needs at least four distinct values")


def phase(seed, role):
    digest = sha256(b"buscraft-rx8/phase/v1\0" + seed + role.encode("ascii")).digest()
    return 250 + digest[0]
