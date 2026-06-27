"""
Views — the Python/Django equivalent of the SvelteKit ``+page.svelte`` /
``+page.server.js`` route files and the static serving from ``app.js``.

Route map (original -> here):
  /                       +page.svelte                      -> home
  /manga-genre/<slug>     manga-genre/[slug]/+page.svelte   -> filter_genre
  /manga-author/<slug>    manga-author/[slug]/+page.svelte  -> filter_author
  /manga-artist/<slug>    manga-artist/[slug]/+page.svelte  -> filter_artist
  /manga-status/<slug>    manga-status/[slug]/+page.svelte  -> filter_status
  /manga-release/<slug>   manga-release/[slug]/+page.svelte -> filter_release
  /advanced               advanced/+page.svelte             -> advanced
  /about                  about/+page.svelte                -> about
  /manga/<slug>           manga/[slug]/+page.server.js       -> manga_detail
  /ipfs/<path>            ./ipfs static (tars)               -> ipfs_file
  /json/<file>            express.static('/json')            -> json_file

The download feature (download page + /download, /remove, /check and dw.json)
has been removed; CDN/IPFS files are assumed to already exist on disk.
"""

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render

from . import data
from .showcase import paginate_showcase, slugify_genre


# --------------------------------------------------------------------------- #
# Listing pages
# --------------------------------------------------------------------------- #
def _render_showcase(request, titles, heading, title_tag):
    ls = request.GET.get("ls", "all")
    page = request.GET.get("page", 1)
    ctx = paginate_showcase(titles, ls, page)
    meta = data.get_meta()
    ctx.update(
        {
            "heading": heading,
            "title_tag": title_tag,
            "cdn": meta.get("cdn", ""),
            "cdn1": meta.get("cdn1", ""),
            "base_path": request.path,
        }
    )
    return render(request, "bm/showcase.html", ctx)


def home(request):
    return _render_showcase(
        request, data.get_titles(), "All Manga", "Home - Bilingual Manga"
    )


def filter_genre(request, slug):
    titles = [
        t
        for t in data.get_titles()
        if any(
            g == slug or slugify_genre(g) == slug for g in t.get("genres", [])
        )
    ]
    return _render_showcase(
        request, titles, f"{slug} Manga", f"{slug} Archives - Bilingual Manga"
    )


def _filter_by_field(request, slug, field, label):
    titles = []
    for t in data.get_titles():
        values = t.get(field, [])
        if isinstance(values, list):
            match = any(str(v) == slug for v in values)
        else:
            match = str(values) == slug
        if match:
            titles.append(t)
    return _render_showcase(
        request, titles, f"{slug} Manga", f"{slug} Archives - Bilingual Manga"
    )


def filter_author(request, slug):
    return _filter_by_field(request, slug, "Author", "Author")


def filter_artist(request, slug):
    return _filter_by_field(request, slug, "Artist", "Artist")


def filter_status(request, slug):
    return _filter_by_field(request, slug, "Status", "Status")


def filter_release(request, slug):
    return _filter_by_field(request, slug, "Release", "Release")


# --------------------------------------------------------------------------- #
# Advanced search (port of advanced/+page.svelte)
# --------------------------------------------------------------------------- #
def advanced(request):
    titles = data.get_titles()

    genres, authors, artists, releases, statuses = set(), set(), set(), set(), set()
    for t in titles:
        genres.update(t.get("genres", []) or [])
        authors.update(t.get("Author", []) or [])
        artists.update(t.get("Artist", []) or [])
        if t.get("Release"):
            releases.add(t["Release"])
        if t.get("Status"):
            statuses.add(t["Status"])

    groups = {
        "genre": {"label": "All Genres", "base": "manga-genre",
                  "items": sorted(genres), "slugify": True},
        "release": {"label": "All Years", "base": "manga-release",
                    "items": sorted(releases), "slugify": False},
        "status": {"label": "All Status", "base": "manga-status",
                   "items": sorted(statuses), "slugify": False},
        "author": {"label": "All Authors", "base": "manga-author",
                   "items": sorted(authors), "slugify": False},
        "artist": {"label": "All Artists", "base": "manga-artist",
                   "items": sorted(artists), "slugify": False},
    }

    selected = request.GET.get("fd", "genre")
    if selected not in groups:
        selected = "genre"

    order = ["genre", "release", "status", "author", "artist"]
    pos = order.index(selected)
    prev_group = order[pos - 1] if pos > 0 else None
    next_group = order[pos + 1] if pos < len(order) - 1 else None

    group = groups[selected]
    entries = [
        {"label": v, "slug": slugify_genre(v) if group["slugify"] else v}
        for v in group["items"]
    ]
    return render(
        request,
        "bm/advanced.html",
        {
            "selected": selected,
            "group": group,
            "entries": entries,
            "order": order,
            "prev_group": prev_group,
            "next_group": next_group,
        },
    )


def about(request):
    return render(request, "bm/about.html", {"title_tag": "About - Bilingual Manga"})


# --------------------------------------------------------------------------- #
# Manga reader / detail (port of manga/[slug]/+page.server.js)
# --------------------------------------------------------------------------- #
def manga_detail(request, slug):
    import json as _json

    enid, lang_from_slug = data.resolve_slug(slug)
    lang = request.GET.get("lang") or lang_from_slug or "en"
    lang = "jp" if str(lang).lower() == "jp" else "en"

    record = data.find_manga_by_id(enid)
    if record is None:
        raise Http404("Not found")

    # Title/meta entry (covers, titles, genres, author, etc. live here).
    title = next(
        (t for t in data.get_titles() if str(t.get("enid")) == str(enid)), {}
    )
    cover_en = record.get("coveren") or title.get("coveren") or ""
    cover_jp = record.get("coverjp") or title.get("coverjp") or ""
    syn_en = record.get("syn_en") or ""
    syn_jp = record.get("syn_jp") or ""

    # Reader vs view mode: the live site shows the reader only when chen/chjp is
    # present in the URL (manga/[slug]/+page.svelte), otherwise the MangaView
    # (cover banner + meta + chapter selector).
    has_chen = request.GET.get("chen") not in (None, "")
    has_chjp = request.GET.get("chjp") not in (None, "")
    reader_mode = has_chen or has_chjp

    common = {
        "enid": enid,
        "lang": lang,
        "entit": title.get("entit") or record.get("entit") or "",
        "jptit": title.get("jptit") or record.get("jptit") or "",
        "cover_en": cover_en,
        "cover_jp": cover_jp,
        "syn_en": syn_en,
        "syn_jp": syn_jp,
        "search_text": title.get("search") or "",
        "genres": title.get("genres") or [],
        "authors": title.get("Author") or [],
        "artists": title.get("Artist") or [],
        "release": title.get("Release") or "",
        "status": title.get("Status") or "",
        "title_tag": (title.get("entit") or "Bilingual Manga") + " - Bilingual Manga",
    }

    if not reader_mode:
        # MangaView mode: build the chapter selector grouped by volume.
        payload = data.build_reader_payload(record)
        side = "jp" if lang == "jp" else "en"
        chapters_names = payload[side]["names"]
        volumes = payload[side]["volumes"] or [
            {"name": "No Volume", "s": 0, "e": max(0, len(chapters_names) - 1)}
        ]
        vol_groups = []
        for vi, v in enumerate(volumes):
            chs = [
                {"name": chapters_names[i] if i < len(chapters_names) else f"Chapter {i+1}",
                 "index": i}
                for i in range(v["s"], v["e"] + 1)
            ]
            vol_groups.append({"name": v["name"], "open": vi == 0, "chapters": chs})
        ctx = dict(common)
        ctx.update({
            "synopsis": syn_jp if lang == "jp" else syn_en,
            "lang_code": side,
            "other_lang": "en" if side == "jp" else "jp",
            "vol_groups": vol_groups,
            "base_path": request.path,
        })
        return render(request, "bm/manga_view.html", ctx)

    # Reader mode.
    payload = data.build_reader_payload(record)

    def _int(name, default=0):
        try:
            return int(request.GET.get(name, default))
        except (TypeError, ValueError):
            return default

    initial = {
        "lang": lang,
        "chen": _int("chen", 0),
        "chjp": _int("chjp", 0),
        "enp": _int("enp", 0),
        "jpp": _int("jpp", 0),
    }
    ctx = dict(common)
    ctx.update({
        "reader_json": _json.dumps(payload),
        "initial_json": _json.dumps(initial),
    })
    return render(request, "bm/reader.html", ctx)


# --------------------------------------------------------------------------- #
# Workbook export (manga-to-workbook study PDF for a chapter)
# --------------------------------------------------------------------------- #
def _title_for(enid):
    return next(
        (t.get("entit") for t in data.get_titles() if str(t.get("enid")) == str(enid)),
        "",
    ) or ""


def _int_or(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def workbook_chapters(request, enid):
    """JSON: the detected story chapters (page-index ranges) for one volume, for
    the reader's editable per-chapter export UI. ``chjp`` selects the volume."""
    import json as _json
    from . import workbook as wb_export

    record = data.find_manga_by_id(enid)
    if record is None:
        raise Http404("Not found")
    ch = _int_or(request.GET.get("chjp", request.GET.get("ch")), 0)
    try:
        seg = wb_export.chapter_segments(record, ch)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain; charset=utf-8")
    return HttpResponse(_json.dumps(seg), content_type="application/json")


def _parse_exclude(request):
    """?exclude=10,14,15 -> {10, 14, 15} (page indices to drop)."""
    raw = request.GET.get("exclude", "")
    return {n for n in (_int_or(p) for p in raw.split(",") if p.strip()) if n is not None}


def _parse_sections(request):
    """Back-matter toggles from ?vocab=0&exercises=0 (default: all on)."""
    def flag(name):
        return request.GET.get(name, "1") not in ("0", "false", "off")
    return {"vocab": flag("vocab"), "exercises": flag("exercises")}


def _parse_comprehension(request):
    """?llm=1 (default model) or ?llm=<model>, with ?nq=<count>; None if off."""
    llm = request.GET.get("llm")
    if not llm or llm == "0":
        return None
    from django.conf import settings as _s
    model = llm if llm not in ("1", "on", "true") else getattr(
        _s, "BM_WORKBOOK_LLM_MODEL", "deepseek-chat")
    return {"model": model, "n": _int_or(request.GET.get("nq"), 8)}


def _workbook_args(request):
    """Common build args shared by export + preview."""
    return {
        "page_start": _int_or(request.GET.get("start")),
        "page_end": _int_or(request.GET.get("end")),
        "label": request.GET.get("label") or None,
        "exclude": _parse_exclude(request),
        "sections": _parse_sections(request),
    }


def workbook_export(request, enid):
    """Render a study workbook PDF and return it as a download. ``chjp`` selects
    the JP volume; ``start``/``end`` restrict to one chapter; ``exclude`` drops
    pages; ``vocab``/``exercises`` toggle back matter; ``llm``/``nq`` add
    comprehension questions; ``label`` overrides the PDF chapter title."""
    from . import workbook as wb_export

    record = data.find_manga_by_id(enid)
    if record is None:
        raise Http404("Not found")
    ch = _int_or(request.GET.get("chjp", request.GET.get("ch")), 0)
    try:
        pdf, filename = wb_export.export_chapter_pdf(
            record, ch, _title_for(enid),
            comprehension=_parse_comprehension(request), **_workbook_args(request))
    except (ValueError, RuntimeError) as exc:
        return HttpResponse(f"Workbook export failed: {exc}", status=500,
                            content_type="text/plain; charset=utf-8")

    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


def workbook_preview(request, enid):
    """Live HTML print-preview of the workbook for the current selection — the
    exact markup the PDF is built from. The LLM is skipped (preview stays fast);
    comprehension is shown as a placeholder note instead."""
    from . import workbook as wb_export

    record = data.find_manga_by_id(enid)
    if record is None:
        raise Http404("Not found")
    ch = _int_or(request.GET.get("chjp", request.GET.get("ch")), 0)
    try:
        html = wb_export.preview_html(record, ch, _title_for(enid), **_workbook_args(request))
    except (ValueError, RuntimeError) as exc:
        return HttpResponse(f"Preview failed: {exc}", status=500,
                            content_type="text/plain; charset=utf-8")
    return HttpResponse(html, content_type="text/html; charset=utf-8")


def workbook_builder(request, enid):
    """Interactive workbook-builder page: pick a JP volume, set the page range,
    click pages to exclude them, toggle back matter / comprehension, see a live
    print-preview, then download the study PDF. Reuses the reader's data layer
    (volume page lists + /ipfs thumbnails) but not its one-page reader UI."""
    import json as _json

    record = data.find_manga_by_id(enid)
    if record is None:
        raise Http404("Not found")
    jp = data.build_reader_payload(record)["jp"]
    volumes = [
        {"name": jp["names"][i] if i < len(jp["names"]) else f"Volume {i + 1}",
         "index": i, "pages": jp["chapters"][i]}
        for i in range(len(jp["chapters"]))
    ]
    ch = _int_or(request.GET.get("chjp"), 0)
    entit = _title_for(enid)
    return render(request, "bm/workbook_builder.html", {
        "enid": enid,
        "entit": entit,
        "title_tag": f"{entit or 'Workbook'} — Workbook builder",
        "volumes_json": _json.dumps(volumes),
        "initial_vol": ch if 0 <= ch < len(volumes) else 0,
        "llm_model": getattr(settings, "BM_WORKBOOK_LLM_MODEL", "deepseek-chat"),
    })


# --------------------------------------------------------------------------- #
# IPFS image serving (tars assumed already present; extracted on demand)
# --------------------------------------------------------------------------- #
def ipfs_file(request, rel_path):
    """
    Serve a manga page image from ``ipfs/<cid>.tar``.

    The archive for the requested CID (the first path segment) is extracted
    into the cache on first use, then the file is streamed from there.
    """
    abs_path = data.resolve_ipfs_file(rel_path)
    if abs_path is None:
        raise Http404()
    return FileResponse(open(abs_path, "rb"))


def cover_file(request, rel_path):
    """Serve a cover image from the appropriate local cover root.

    The leading path segment (e.g. "manga_cover" or "wp-content") selects the
    cover directory; see settings.BM_COVER_DIRS.
    """
    abs_path = data.resolve_cover_file(rel_path)
    if abs_path is None:
        raise Http404()
    return FileResponse(open(abs_path, "rb"))


def ocr_file(request, cid):
    """Serve an OCR JSON file from the local ocr folder, by CID."""
    if cid.endswith(".json"):
        cid = cid[: -len(".json")]
    abs_path = data.resolve_ocr_file(cid)
    if abs_path is None:
        raise Http404()
    return FileResponse(open(abs_path, "rb"), content_type="application/json")


# --------------------------------------------------------------------------- #
# Raw JSON serving (like express.static('/json') in the original)
# --------------------------------------------------------------------------- #
def json_file(request, filename):
    """Serve a raw file from the json folder, like express.static did."""
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise Http404()
    path = settings.BM_JSON_DIR / filename
    if not path.exists():
        raise Http404()
    with open(path, "rb") as fh:
        body = fh.read()
    return HttpResponse(body, content_type="application/json")


def not_found(request, exception=None):
    """Port of +error.svelte — simple 404 page."""
    return render(request, "bm/error.html", {"title_tag": "Not found"}, status=404)
