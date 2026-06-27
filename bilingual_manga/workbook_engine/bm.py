"""BM (Bilingual Manga) source adapter: build a study workbook PDF directly from
a pre-computed bilingual job, skipping pcleaner OCR/clean and the machine
translation step. Used by the Bilingual-Manga archive app's "Export workbook
PDF" feature.

Input is a manifest JSON (see build_from_manifest); output is the workbook PDF.
Each manga page renders as a three-column sheet [JP | blank practice | EN page];
the per-line dialogue sheet and machine translation are intentionally dropped —
the matched, published English page already carries the meaning.
"""
import argparse
import json
import shutil
from pathlib import Path

from PIL import Image

from .bm_clean import erase_boxes
from .cache import PageCache
from .meta import build_meta
from .panels import detect_panels, group_by_panel, order_boxes
from .render import render_html, render_pdf
from .workbook import build_workbook


def _boxes_to_xyxy(boxes, scale_x, scale_y):
    """BM OCR bubble dicts -> render/order box dicts {x1,y1,x2,y2,text}: the
    bubble's `lines` are joined into one utterance and coords scaled to the real
    image (BM stores them in the OCR's own img_w x img_h pixel space)."""
    out = []
    for b in boxes:
        left = float(b.get("left", 0)) * scale_x
        top = float(b.get("top", 0)) * scale_y
        w = float(b.get("width", 0)) * scale_x
        h = float(b.get("height", 0)) * scale_y
        lines = b.get("lines")
        text = "".join(lines) if lines is not None else b.get("text", "")
        out.append({"x1": int(left), "y1": int(top),
                    "x2": int(left + w), "y2": int(top + h), "text": text})
    return out


def _assemble(manifest, work_dir, log=print, run_llm=True, cache_dir=None):
    """Build the workbook data dict (+ staged jp_dir) from a manifest. Shared by
    the PDF and the HTML-preview entry points. ``run_llm=False`` skips the
    (slow/paid) comprehension call — used for live preview. ``cache_dir`` enables
    the per-page artifact cache (panel order, cleaned image, furigana/kanji), so
    re-previewing overlapping ranges only rebuilds pages that actually changed."""
    if isinstance(manifest, (str, Path)):
        manifest = json.loads(Path(manifest).read_text(encoding="utf-8"))
    work_dir = Path(work_dir)
    jp_dir = work_dir / "jp"
    cleaned_dir = work_dir / "cleaned"
    jp_dir.mkdir(parents=True, exist_ok=True)
    cleaned_dir.mkdir(parents=True, exist_ok=True)
    cache = PageCache(cache_dir)

    chapter = manifest.get("chapter", "chapter")
    pages = manifest.get("pages", [])
    ordered_files, ocr_pages, cleaned_map, en_map, page_keys = [], {}, {}, {}, {}

    for i, pg in enumerate(pages, 1):
        src = Path(pg["jp_image"])
        # Stage the JP page under a stable, unique name: render reads originals
        # from one dir by filename, but source pages live in scattered caches.
        name = f"{i:03d}{src.suffix.lower() or '.jpg'}"
        staged = jp_dir / name
        shutil.copyfile(src, staged)
        ordered_files.append(name)
        raw = pg.get("boxes") or []
        # Key on the ORIGINAL source (its mtime is stable across builds, unlike
        # the freshly-copied staged file) plus the raw OCR boxes.
        key = cache.key(src, raw)
        page_keys[name] = key

        # Manga reading order (panel-aware), matching the pcleaner OCR path.
        ordered = cache.get_json("order", key)
        if ordered is None:
            with Image.open(staged) as im:
                W, H = im.size
            iw = next((b.get("img_w") for b in raw if b.get("img_w")), W) or W
            ih = next((b.get("img_h") for b in raw if b.get("img_h")), H) or H
            boxes = _boxes_to_xyxy(raw, W / iw, H / ih)
            panels = detect_panels(staged)
            ordered = []
            for grp in group_by_panel(boxes, panels):
                ordered += order_boxes(grp)
            cache.put_json("order", key, ordered)
        ocr_pages[name] = ordered

        # Blank practice copy: white out the bubbles ourselves (no pcleaner/GPU).
        coords = [(b["x1"], b["y1"], b["x2"], b["y2"]) for b in ordered]
        clean_dest = cache.file_path("clean", key, src.suffix.lower() or ".jpg")
        if clean_dest is not None and clean_dest.is_file():
            cleaned_map[name] = str(clean_dest)            # cache hit
        elif clean_dest is not None:
            PageCache.commit_file(
                lambda tmp: erase_boxes(staged, coords, tmp), clean_dest)
            cleaned_map[name] = str(clean_dest)
        else:                                              # caching disabled
            cleaned_map[name] = str(erase_boxes(staged, coords, cleaned_dir / name))

        en = pg.get("en_image") or ""
        if en and Path(en).exists():
            en_map[name] = str(Path(en))
        log(f"page {i}/{len(pages)}: {len(ordered)} bubbles"
            + ("" if en_map.get(name) else " (no EN match)"))

    workbook = build_workbook(ordered_files, ocr_pages, cleaned_map,
                              chapter=chapter, translate=False, en_map=en_map,
                              with_kanji=True, page_cache=cache, page_keys=page_keys,
                              mt_scored=True)

    # Optional DeepSeek/Claude reading-comprehension questions (in Japanese), shown
    # at the end of the workbook. The published EN already carries the meaning, so
    # we do NOT use the LLM for translation here — only comprehension Q&A.
    comp = manifest.get("comprehension") or {}
    model = comp.get("model")
    if model and run_llm:
        from . import llm
        lines = [(d["plain"], d.get("en", ""))
                 for p in workbook["pages"] for d in p["dialog"]]
        try:
            workbook["questions"] = llm.comprehension(
                chapter, lines, model, n=int(comp.get("n", 8)))
            log(f"comprehension: {len(workbook['questions'])} questions ({model})")
        except RuntimeError as e:        # degrade gracefully — keep the workbook
            log(f"comprehension skipped: {e}")
            workbook["questions"] = []

    workbook["meta"] = build_meta({
        "chapter": chapter,
        "pages": len(ordered_files),
        "source": "bilingual-manga",
        "with_llm": bool(model and run_llm),
        "model": model if run_llm else None,
        "reuse": False,
    })
    return workbook, jp_dir


def build_from_manifest(manifest, work_dir, out_pdf, log=print, cache_dir=None):
    """manifest: dict (or JSON path) with ``{"chapter", "pages":[{jp_image,
    en_image, boxes}], "sections"?, "comprehension"?}``. Builds the workbook
    (furigana / POS / vocab / exercises / kanji from the JP bubble text — no
    translation) and renders the front [JP|Clean] / back [EN|Kanji] PDF.
    ``cache_dir`` enables the per-page artifact cache."""
    if isinstance(manifest, (str, Path)):
        manifest = json.loads(Path(manifest).read_text(encoding="utf-8"))
    work_dir = Path(work_dir)
    workbook, jp_dir = _assemble(manifest, work_dir, log, run_llm=True,
                                 cache_dir=cache_dir)
    (work_dir / "workbook.json").write_text(
        json.dumps(workbook, ensure_ascii=False, indent=2), encoding="utf-8")
    render_pdf(workbook, jp_dir, out_pdf, back="en_extra",
               sections=manifest.get("sections"))
    return out_pdf


def html_from_manifest(manifest, work_dir, log=print, run_llm=False, cache_dir=None):
    """Same build as the PDF but returns the HTML string (the print preview).
    Skips the LLM by default so live preview stays fast/free. ``cache_dir``
    enables the per-page artifact cache (big win for the live builder)."""
    if isinstance(manifest, (str, Path)):
        manifest = json.loads(Path(manifest).read_text(encoding="utf-8"))
    work_dir = Path(work_dir)
    workbook, jp_dir = _assemble(manifest, Path(work_dir), log, run_llm=run_llm,
                                 cache_dir=cache_dir)
    return render_html(workbook, jp_dir, back="en_extra",
                       sections=manifest.get("sections"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="Build a workbook PDF from a Bilingual-Manga job manifest.")
    ap.add_argument("manifest", help="path to the manifest JSON")
    ap.add_argument("-o", "--out", default="workbook.pdf")
    ap.add_argument("-w", "--work", default="work_bm")
    a = ap.parse_args()
    build_from_manifest(a.manifest, a.work, a.out)
