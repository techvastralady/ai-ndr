"""Content-addressed blob storage for dataset audio and manifests.

Local filesystem in development; the interface is small so an S3-compatible backend can replace it later.
Paths are always brands/<brand_id>/<kind>/<sha256[:2]>/<sha256><ext>, never user-controlled names.
"""

import hashlib
import os
import sys
import uuid
from pathlib import Path


def fs_path(p: Path) -> Path:
    """On Windows, use the extended-length form (\\\\?\\...) so deep project folders never hit the 260-char limit."""
    if sys.platform == "win32":
        s = str(p)
        if not s.startswith("\\\\?\\"):
            return Path("\\\\?\\" + s)
    return p


ALLOWED_KINDS = {"audio", "manifests", "checkpoints"}


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, brand_id: uuid.UUID, kind: str, digest: str, ext: str) -> Path:
        if kind not in ALLOWED_KINDS or not digest.isalnum() or (ext and not ext[1:].isalnum()):
            raise ValueError("invalid storage key")
        p = (self.root / "brands" / str(brand_id) / kind / digest[:2] / f"{digest}{ext}").resolve()
        if self.root not in p.parents:
            raise ValueError("path escapes storage root")
        return p

    def put(self, brand_id: uuid.UUID, kind: str, data: bytes, ext: str = "") -> tuple[str, str]:
        """Store bytes; returns (key, sha256). Identical content is stored once."""
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(brand_id, kind, digest, ext)
        target = fs_path(path)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)  # atomic: never a half-written file
        return path.relative_to(self.root).as_posix(), digest

    def path_for(self, key: str) -> Path:
        """Filesystem path for a stored key (extended-length form on Windows)."""
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("path escapes storage root")
        return fs_path(p)

    def read(self, key: str) -> bytes:
        return self.path_for(key).read_bytes()

    def brand_usage_bytes(self, brand_id: uuid.UUID) -> int:
        base = fs_path(self.root / "brands" / str(brand_id))
        return sum(f.stat().st_size for f in base.rglob("*") if f.is_file()) if base.exists() else 0
