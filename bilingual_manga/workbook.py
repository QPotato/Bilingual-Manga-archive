"""Export a BM title's chapter as a study workbook PDF (in-process).

Resolves the JP pages, their bubble-level OCR, and the human-matched EN pages
for one chapter, then runs the vendored workbook engine (``workbook_engine.bm``)
to render the three-column [JP | blank practice | EN] study workbook PDF.

No subprocess / second virtualenv: the BM-catalog path never touches OCR,
cleaning or translation, so it needs only CPU-light deps (fugashi, jamdict,
weasyprint, pillow, numpy).
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

from django.conf import settings

from . import data
from .segment import segment_volume
from .workbook_engine.bm import build_from_manifest, html_from_manifest


def _ipfs_url_to_path(url):
    """Resolve a '/ipfs/<cid>/<...>/<page>' reader URL to an on-disk file path."""
    if not url:
        return None
    rel = url.split("/ipfs/", 1)[-1]
    return data.resolve_ipfs_file(rel)


def chapter_segments(record, ch):
    """Detected story chapters for volume index ``ch``, as page-index ranges into
    that volume. Returns ``{"n_pages", "front_matter", "chapters": [{n, start,
    end}]}`` (start/end are 0-based, inclusive). Empty ``chapters`` => one-shot /
    no markers => treat the whole volume as a single chapter."""
    payload = data.build_reader_payload(record)
    jp = payload["jp"]
    if ch < 0 or ch >= len(jp["chapters"]):
        raise ValueError(f"volume {ch} out of range (jp has {len(jp['chapters'])})")
    jp_urls = jp["chapters"][ch]
    cid = jp["ocr"][ch] if ch < len(jp["ocr"]) else ""
    ocr_path = data.resolve_ocr_file(cid) if cid else None
    if not ocr_path:
        return {"n_pages": len(jp_urls), "front_matter": 0, "chapters": []}
    ocr = json.loads(Path(ocr_path).read_text(encoding="utf-8"))
    seg = segment_volume(ocr)
    stem_to_idx = {Path(u).name.rsplit(".", 1)[0]: i for i, u in enumerate(jp_urls)}
    chapters = []
    for c in seg["chapters"]:
        s, e = stem_to_idx.get(c["start"]), stem_to_idx.get(c["end"])
        if s is not None and e is not None:
            chapters.append({"n": c["n"], "start": s, "end": e})
    front = sum(1 for k in seg["front_matter"] if k in stem_to_idx)
    return {"n_pages": len(jp_urls), "front_matter": front, "chapters": chapters}


def _cache_dir():
    """The per-page artifact cache root (None if disabled via empty setting)."""
    return getattr(settings, "BM_WORKBOOK_CACHE_DIR", "") or None


def _ensure_llm_key():
    """Make the DeepSeek key visible to the vendored llm module (which reads
    $DEEPSEEK_API_KEY) by loading it from BM_DEEPSEEK_KEY_FILE when unset."""
    if os.environ.get("DEEPSEEK_API_KEY"):
        return
    path = Path(getattr(settings, "BM_DEEPSEEK_KEY_FILE", "") or "")
    if path.is_file():
        text = path.read_text(encoding="utf-8").strip()
        key = text.split("=", 1)[1].strip() if text.startswith("DEEPSEEK_API_KEY=") else text
        if key:
            os.environ["DEEPSEEK_API_KEY"] = key


def build_manifest(record, ch, title="", page_start=None, page_end=None, label=None,
                   comprehension=None, exclude=None, sections=None):
    """Assemble the engine job manifest for JP volume index ``ch``.

    ``page_start`` / ``page_end`` (0-based, inclusive) restrict the build to one
    chapter's page range; ``exclude`` is a set of page indices to drop within it;
    ``label`` overrides the chapter title; ``comprehension`` requests LLM Q&A;
    ``sections`` toggles back matter (e.g. ``{"vocab": True, "exercises": False}``).
    Returns ``{"chapter", "pages", "comprehension"?, "sections"?}``.
    """
    exclude = set(exclude or ())
    payload = data.build_reader_payload(record)
    jp, en, img = payload["jp"], payload["en"], payload["img_data"]

    if ch < 0 or ch >= len(jp["chapters"]):
        raise ValueError(f"volume {ch} out of range (jp has {len(jp['chapters'])})")

    jp_urls = jp["chapters"][ch]
    en_chapters = en["chapters"]
    cid = jp["ocr"][ch] if ch < len(jp["ocr"]) else ""
    ocr_path = data.resolve_ocr_file(cid) if cid else None
    ocr = json.loads(Path(ocr_path).read_text(encoding="utf-8")) if ocr_path else {}
    jp_to_en = img.get("jp", {})

    max_pages = getattr(settings, "BM_WORKBOOK_MAX_PAGES", 0)
    pages = []
    for i, jp_url in enumerate(jp_urls):
        # i stays the ABSOLUTE page index in the volume (the EN page match keys on
        # it); the optional [page_start, page_end] window selects one chapter.
        if page_start is not None and i < page_start:
            continue
        if page_end is not None and i > page_end:
            continue
        if i in exclude:                  # user-excluded page
            continue
        if max_pages and len(pages) >= max_pages:
            break
        jp_path = _ipfs_url_to_path(jp_url)
        if jp_path is None:
            continue  # page not present on disk; skip rather than fail the whole export
        stem = Path(jp_url).name.rsplit(".", 1)[0]      # "001.jpg" -> "001" (OCR key)
        boxes = ocr.get(stem, [])

        # Human-curated page match: JP page (ch_i) -> EN "enChap_enPage".
        en_path = ""
        val = jp_to_en.get(f"{ch}_{i}")
        if val and "_" in val:
            try:
                ec, ep = (int(x) for x in val.split("_", 1))
            except ValueError:
                ec = ep = -1
            if 0 <= ec < len(en_chapters) and 0 <= ep < len(en_chapters[ec]):
                p = _ipfs_url_to_path(en_chapters[ec][ep])
                en_path = str(p) if p else ""

        pages.append({"jp_image": str(jp_path), "en_image": en_path, "boxes": boxes})

    vol_name = jp["names"][ch] if ch < len(jp["names"]) else f"Volume {ch + 1}"
    default = f"{title} — {vol_name}" if title else vol_name
    out = {"chapter": label or default, "pages": pages}
    if comprehension:
        out["comprehension"] = comprehension
    if sections:
        out["sections"] = sections
    return out


def export_chapter_pdf(record, ch, title="", page_start=None, page_end=None,
                       label=None, comprehension=None, exclude=None, sections=None):
    """Build the workbook PDF for volume ``ch`` (optional chapter range, excluded
    pages, back-matter toggles, LLM comprehension); returns (pdf_bytes, filename)."""
    if comprehension:
        _ensure_llm_key()
    manifest = build_manifest(record, ch, title, page_start, page_end, label,
                              comprehension, exclude, sections)
    if not manifest["pages"]:
        raise ValueError("no pages resolved for this selection (images present on disk?)")

    work = Path(tempfile.mkdtemp(prefix="bm_workbook_"))
    try:
        out_pdf = work / "workbook.pdf"
        build_from_manifest(manifest, work / "build", out_pdf,
                            log=lambda *a, **k: None, cache_dir=_cache_dir())
        pdf = out_pdf.read_bytes()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in manifest["chapter"])
    return pdf, f"{safe.strip() or 'workbook'}.pdf"


def preview_html(record, ch, title="", page_start=None, page_end=None, label=None,
                 exclude=None, sections=None, comprehension=None):
    """Build the workbook as an HTML string (the live print preview) — identical
    markup to the PDF, but the LLM is skipped so it stays fast/free."""
    manifest = build_manifest(record, ch, title, page_start, page_end, label,
                              comprehension, exclude, sections)
    if not manifest["pages"]:
        raise ValueError("no pages resolved for this selection (images present on disk?)")
    work = Path(tempfile.mkdtemp(prefix="bm_preview_"))
    try:
        return html_from_manifest(manifest, work / "build", log=lambda *a, **k: None,
                                  run_llm=False, cache_dir=_cache_dir())
    finally:
        shutil.rmtree(work, ignore_errors=True)
