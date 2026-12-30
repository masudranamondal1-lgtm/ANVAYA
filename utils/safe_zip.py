"""Reading a member of a zip without letting a small file unpack into an enormous one."""
from __future__ import annotations

import zipfile

MAX_MEMBER = 512 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024


def check(z: zipfile.ZipFile, max_total: int = MAX_TOTAL) -> None:
    """Refuse an archive that says it unpacks to more than `max_total` bytes."""
    total = sum(i.file_size for i in z.infolist())
    if total > max_total:
        raise ValueError(f"The archive unpacks to {total / 1e6:.0f} MB; the limit is {max_total / 1e6:.0f} MB.")


def read(z: zipfile.ZipFile, name: str, limit: int = MAX_MEMBER) -> bytes:
    """The bytes of one member, stopping at `limit` whatever size the archive declares."""
    with z.open(name) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"'{name}' unpacks to more than {limit / 1e6:.0f} MB.")
    return data
