"""Content-addressed blob storage for dataset audio and manifests.

Local filesystem in development; the interface is small so an S3-compatible backend can replace it later.
Paths are always brands/<brand_id>/<kind>/<sha256[:2]>/<sha256><ext>, never user-controlled names.
"""

import hashlib
import os
import uuid
from pathlib import Path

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
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)  # atomic: never a half-written file
        return path.relative_to(self.root).as_posix(), digest

    def path_for(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("path escapes storage root")
        return p

    def read(self, key: str) -> bytes:
        return self.path_for(key).read_bytes()

    def brand_usage_bytes(self, brand_id: uuid.UUID) -> int:
        base = self.root / "brands" / str(brand_id)
        return sum(f.stat().st_size for f in base.rglob("*") if f.is_file()) if base.exists() else 0
