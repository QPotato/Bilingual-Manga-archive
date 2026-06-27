"""Per-page artifact cache for the BM workbook build.

Re-previewing overlapping page ranges (the workbook builder) re-runs the same
expensive per-page work — panel detection, box-erasing the practice image, and
furigana/kanji enrichment — even when the source page and its OCR boxes have not
changed. This caches those artifacts on disk, keyed by the source image (path +
size + mtime) and its OCR boxes, so a re-preview only rebuilds pages that
actually changed (e.g. a newly included page); excluding a page or toggling back
matter then costs no per-page work at all.

Standalone (no Django): the cache root is passed in explicitly; when it is None
every call is a miss and nothing is written, so the normal pcleaner pipeline is
unaffected unless it opts in.
"""
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

# Bump to invalidate every cached artifact after a logic change that alters
# output (erase padding, panel heuristic, furigana/kanji output, page shape, ...).
CACHE_VERSION = "3"


def _atomic_write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f"{path.name}.{uuid4().hex}.tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class PageCache:
    """Tiny content-addressed disk cache. Artifacts are grouped by ``kind``
    (sub-folder) and named by a per-page ``key``. Disabled (all misses) when no
    root is given."""

    def __init__(self, root=None):
        self.root = Path(root) if root else None

    @property
    def enabled(self):
        return self.root is not None

    def key(self, src_path, boxes):
        """Stable id for one source page + its OCR boxes: the image identity
        (path/size/mtime — BM pages are immutable) plus the raw box list, so any
        change to either invalidates the cached artifacts for that page."""
        h = hashlib.sha1()
        h.update(CACHE_VERSION.encode())
        h.update(str(src_path).encode("utf-8", "replace"))
        try:
            st = os.stat(src_path)
            h.update(f"|{st.st_size}|{int(st.st_mtime)}".encode())
        except OSError:
            pass
        h.update(json.dumps(boxes, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        return h.hexdigest()

    def _path(self, kind, key, suffix):
        return self.root / kind / f"{key}{suffix}"

    # -- JSON artifacts (ordered boxes, per-page workbook payload) -------------
    def get_json(self, kind, key):
        if not self.root:
            return None
        p = self._path(kind, key, ".json")
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        except (OSError, ValueError):
            return None

    def put_json(self, kind, key, obj):
        if not self.root:
            return
        try:
            _atomic_write_text(self._path(kind, key, ".json"),
                               json.dumps(obj, ensure_ascii=False))
        except OSError:
            pass

    # -- File artifacts (the cleaned practice image) --------------------------
    def file_path(self, kind, key, suffix):
        """Final cache path for a file artifact (parent dir ensured), or None
        when caching is disabled. Use ``is_file()`` on it to test for a hit."""
        if not self.root:
            return None
        p = self._path(kind, key, suffix)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @staticmethod
    def commit_file(write_fn, dest):
        """Produce a file artifact at ``dest`` atomically: ``write_fn(tmp)`` writes
        to a unique temp path (keeping ``dest``'s suffix so image format is
        inferred), which is then renamed into place. Returns ``dest``."""
        tmp = dest.parent / f"{dest.stem}.{uuid4().hex}{dest.suffix}"
        write_fn(tmp)
        os.replace(tmp, dest)
        return dest
