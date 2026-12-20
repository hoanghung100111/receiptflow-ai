"""RFC 9562 UUIDv7 generator paired with 64-bit perceptual dHash bitwise utilities."""

import os
import time
import uuid


def generate_uuid7(*, timestamp_ms: int | None = None) -> str:
    """Generate a time-ordered RFC 9562 UUIDv7 string using pure stdlib."""
    unix_ts_ms = int(time.time() * 1000) if timestamp_ms is None else int(timestamp_ms)
    ts_48 = unix_ts_ms & ((1 << 48) - 1)
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & ((1 << 62) - 1)

    uuid_int = (ts_48 << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return str(uuid.UUID(int=uuid_int))


def parse_dhash_64(value: str | int) -> int:
    """Convert 16-hex-char or 64-bit-string dHash into unsigned 64-bit integer."""
    if isinstance(value, int):
        return value & ((1 << 64) - 1)
    cleaned = value.strip()
    if not cleaned:
        return 0
    if len(cleaned) == 64 and set(cleaned) <= {"0", "1"}:
        return int(cleaned, 2)
    return int(cleaned[:16], 16) & ((1 << 64) - 1)


def format_dhash_bitstring(dhash_hex: str) -> str:
    """Format hex dHash into 64-character binary bitstring for PostgreSQL BIT(64)."""
    if not dhash_hex.strip():
        return "0" * 64
    return f"{parse_dhash_64(dhash_hex):064b}"


def hamming_distance_64(hash_a: str | int, hash_b: str | int) -> int:
    """Compute exact 64-bit Hamming distance via bitwise XOR population count."""
    return (parse_dhash_64(hash_a) ^ parse_dhash_64(hash_b)).bit_count()


def split_dhash_16bit_chunks(dhash_hex: str | int) -> tuple[int, int, int, int]:
    """Split 64-bit dHash into four unsigned 16-bit integers [0, 65535] for Postgres MIH."""
    val = parse_dhash_64(dhash_hex)
    return (
        (val >> 48) & 0xFFFF,
        (val >> 32) & 0xFFFF,
        (val >> 16) & 0xFFFF,
        val & 0xFFFF,
    )
