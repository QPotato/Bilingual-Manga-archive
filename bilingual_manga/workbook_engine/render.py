"""Render workbook data -> PDF via WeasyPrint. Self-contained HTML/CSS, embeds images.

Each manga page produces two consecutive sheets: an images sheet (original panel +
blank practice copy) and a dialogue sheet (furigana + English). The vocabulary
summary follows, then the exercises and answer-key appendix.
"""
import base64
import imghdr
from pathlib import Path

from weasyprint import HTML

CSS = """
@page { size: A4 landscape; margin: 10mm; }
* { box-sizing: border-box; }
body { font-family: "Noto Sans CJK JP", "Noto Serif CJK JP", "Yu Gothic",
       "Meiryo", "MS Gothic", sans-serif; color: #111; margin: 0; }
/* Furigana above the kanji. WeasyPrint has no native ruby layout (it renders
   <rt> inline after the base), so place the reading with absolute positioning:
   the <ruby> is an inline-block anchor on the normal baseline and the <rt> is
   centered just above it. Containers holding ruby get extra line-height below so
   the reading doesn't collide with the line above. */
ruby { display: inline-block; position: relative; }
ruby rt { position: absolute; bottom: 100%; left: -1em; right: -1em;
          margin-bottom: -0.3em; font-size: 0.5em; line-height: 1; font-weight: normal;
          text-align: center; white-space: nowrap; }
.dialog .ja, .v .jp, .ex .item, .q .item, .answers .item { line-height: 2.0; }
h1 { font-size: 22pt; }
.summary h1 { margin-bottom: 12px; }
/* Vocabulary list: block entries flowed in CSS multi-columns. Avoids the flex/
   inline-flex chip layout that WeasyPrint renders as blank. */
.vocab-group { margin-bottom: 14px; }
.vocab-group h2 { border-bottom: 2px solid #333; padding-bottom: 2px; margin: 0 0 7px; font-size: 14pt; }
.vocab-group h2 .sub { font-size: 10pt; color: #888; font-weight: normal; }
.vocab-cols { column-count: 4; column-gap: 18px; }
.v { break-inside: avoid; margin: 0 0 7px; }
.v .jp { font-size: 12pt; }
.v .en { display: block; font-size: 8.5pt; color: #667; }
.v .lvl { font-size: 7pt; border: 1px solid; border-radius: 3px; padding: 0 3px; margin-left: 5px;
          vertical-align: 1px; background: #ffe1e1; color: #c0271f; border-color: #f0a3a0; }
/* JLPT level colours: N5 blue, N4 green, N3 yellow, N2 orange, N1 / outside-JLPT red */
.v .lvl.n5 { background: #e1ecff; color: #1d4ed8; border-color: #9db8f0; }
.v .lvl.n4 { background: #e3f6e3; color: #1f8a3b; border-color: #9ad6a3; }
.v .lvl.n3 { background: #fff6cc; color: #8a7000; border-color: #e6cf6b; }
.v .lvl.n2 { background: #ffe9d1; color: #c2620e; border-color: #f0bd86; }
.v .lvl.n1 { background: #ffe1e1; color: #c0271f; border-color: #f0a3a0; }
.page { page-break-after: always; }
.page:last-child { page-break-after: auto; }
.images { display: flex; gap: 8px; }
/* Two equal columns: front [JP | Clean], back [English | Extra]. */
.images .col { flex: 1 1 0; min-width: 0; text-align: center; }
.images img { max-width: 100%; max-height: 188mm; object-fit: contain; border: 1px solid #ddd; }
/* Back-sheet 'Extra' column: the per-page Kanji summary. */
.images.back .col.extra { text-align: left; padding: 4px 8px; overflow: hidden; }
.kj-title { font-size: 11pt; font-weight: bold; margin-bottom: 6px; }
.kj-title .kj-note { font-size: 8pt; color: #999; font-weight: normal; }
/* Two columns of kanji cards to use the back-sheet Extra width. Cards flow top-to-
   bottom then into the second column; .kj's break-inside:avoid keeps each intact. */
.kj-cards { column-count: 2; column-gap: 8px; }
.kj { border: 1px solid #e2e2e2; border-radius: 6px; padding: 4px 7px; margin: 0 0 6px;
      break-inside: avoid; }
.kj-h { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }
.kj-c { font-size: 20pt; line-height: 1; font-weight: bold; }
.kj-m { font-size: 8pt; color: #444; }
.kj-r { font-size: 9.5pt; color: #555; margin-top: 1px; }
.kj-t { display: inline-block; width: 2.4em; color: #aaa; font-size: 7.5pt;
        text-transform: uppercase; }
.kj .rd { margin-right: 5px; white-space: nowrap; }
.kj .rd.used { background: #fff3b0; color: #7a5b00; font-weight: bold;
               border-radius: 3px; padding: 0 3px; }
.dialog { font-size: 12pt; }
.dialog .line { display: flex; gap: 12px; margin: 4px 0; padding-bottom: 4px;
                border-bottom: 1px solid #eee; break-inside: avoid; }
.dialog .ja { flex: 1 1 50%; }
.dialog .en { flex: 1 1 50%; color: #555; }
.ex h1 { margin-bottom: 12px; }
.ex .sec { break-inside: avoid; margin-bottom: 14px; }
.ex .sec h2 { font-size: 14pt; border-bottom: 2px solid #333; padding-bottom: 2px; margin: 0 0 2px; }
.ex .instr { color: #666; font-size: 9.5pt; margin-bottom: 6px; }
.ex ol, .ex .grid { list-style: none; padding: 0; margin: 0; }
.ex .grid { display: flex; flex-wrap: wrap; gap: 6px 18px; }
.ex .item { break-inside: avoid; padding: 3px 0 22px; min-width: 0; }
.ex .grid .item { flex: 1 1 30%; padding-bottom: 16px; }
.ex .grid.col2 .item { flex: 1 1 45%; }
/* Blank ruled line(s) for hand-written answers (e.g. furigana cloze readings). */
.ex .wl { border-bottom: 1px solid #bbb; height: 26px; margin-top: 6px; }
/* A worksheet is one full page: stretch to the printable height and spread the
   items vertically so each exercise fills its page with room to write. The
   matching solution renders on the following (back) page. */
.ex.worksheet { display: flex; flex-direction: column; min-height: 185mm; }
.ex.worksheet h1 { flex: 0 0 auto; }
.ex.worksheet .fill { flex: 1 1 auto; }
.ex.worksheet ol.list.fill { display: flex; flex-direction: column; justify-content: space-between; }
.ex.worksheet ol.grid.fill { align-content: space-between; }
.ex .sol { color: #888; font-weight: normal; font-size: 14pt; }
/* Translation matching: two columns the learner connects with drawn lines. */
.match { display: flex; gap: 80px; padding: 6px 0 0; }
.match .mc { flex: 1 1 0; }
.match .mc.en { text-align: right; }
.match .row { display: flex; align-items: center; gap: 8px; padding: 6px 0; break-inside: avoid; }
.match .mc.en .row { flex-direction: row-reverse; }
.match .row .lt { color: #888; font-weight: bold; }
.match .mc.jp .row { justify-content: flex-start; }
.qn { color: #888; font-weight: bold; margin-right: 4px; }
.big { font-size: 13pt; }
.blank { display: inline-block; min-width: 90px; border-bottom: 1px solid #999; }
.bank { color: #557; font-size: 9.5pt; margin-left: 8px; }
.answers .sec h2 { font-size: 12pt; }
.answers .item { font-size: 10pt; padding: 2px 0; }
.q .item { padding: 4px 0 8px; }
.q .write { height: 56px; border-bottom: 1px solid #ccc; margin-top: 4px; }
/* Build-info colophon: provenance for debugging a generated workbook. */
.colophon h1 { font-size: 16pt; color: #555; }
.colophon .meta { font-family: "Consolas", "Courier New", monospace; font-size: 9pt; color: #555; }
.colophon .row { display: flex; gap: 12px; padding: 2px 0; border-bottom: 1px solid #f0f0f0; }
.colophon .row .k { flex: 0 0 130px; color: #999; }
.colophon .row .v { flex: 1 1 auto; word-break: break-all; }
"""


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _data_uri(path: Path) -> str:
    path = Path(path)
    if not path.exists():
        return ""
    data = path.read_bytes()
    # Sniff the real format: some sources are PNGs (often with alpha) mislabeled
    # .jpg, and an image/jpeg data URI for PNG bytes won't decode.
    kind = imghdr.what(None, h=data)
    mime = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp",
            "gif": "image/gif"}.get(kind) or (
        "image/png" if path.suffix.lower() == ".png" else "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _wordlist(words):
    if not words:
        return '<div class="v" style="color:#aaa">—</div>'
    out = []
    for w in words:
        gloss = f'<span class="en">{_esc(w["en"])}</span>' if w.get("en") else ""
        lvl = (f'<span class="lvl {_esc(w["jlpt"].lower())}">{_esc(w["jlpt"])}</span>'
               if w.get("jlpt") else "")
        out.append(f'<div class="v"><span class="jp">{w["furigana"]}</span>{lvl}{gloss}</div>')
    return "".join(out)


def _vocab_group(jp, en, words):
    return (f'<div class="vocab-group"><h2>{jp} <span class="sub">{en}</span></h2>'
            f'<div class="vocab-cols">{_wordlist(words)}</div></div>')


def _summary_section(vocab):
    return (
        '<section class="summary page">'
        '<h1>Vocabulary Summary 語彙</h1>'
        f'{_vocab_group("動詞", "Verbs", vocab["verbs"])}'
        f'{_vocab_group("名詞", "Nouns", vocab["nouns"])}'
        f'{_vocab_group("形容詞", "Adjectives", vocab["adjectives"])}'
        '</section>')


def _grammar_section(items):
    rows = "".join(
        f'<li class="item"><span class="big">{_esc(g["point"])}</span> '
        f'<span style="color:#666">{_esc(g["explain"])}</span>'
        f'<div style="color:#444;margin-top:2px">{_esc(g["example"])}</div></li>'
        for g in items)
    return f'<section class="ex page"><h1>Grammar 文法</h1><ol>{rows}</ol></section>'


def _images(orig, cleaned):
    """Front side: original panel + blank practice copy (two columns)."""
    right = (f'<img src="{cleaned}">' if cleaned
             else '<div style="color:#aaa">(no cleaned image)</div>')
    return (f'<div class="images">'
            f'<div class="col"><img src="{orig}"></div>'
            f'<div class="col">{right}</div></div>')


def _read_span(r, used):
    return f'<span class="rd{" used" if used else ""}">{_esc(r)}</span>'


def _kanji_cards(cards):
    """Per-page Kanji summary for the back-sheet Extra column: glyph + meaning +
    on/kun readings, with the reading(s) used in this page's context highlighted."""
    if not cards:
        return ""
    out = []
    for c in cards:
        n = c.get("n")
        badge = f'<span class="lvl n{n}">N{n}</span>' if n else ""
        meanings = _esc("; ".join(c.get("meanings", [])[:3]))
        ctx = c.get("context", set())
        on = " ".join(_read_span(o, o in ctx) for o in c["on"]) or "—"
        kun = " ".join(_read_span(k, k in ctx) for k in c["kun"]) or "—"
        out.append(
            f'<div class="kj"><div class="kj-h"><span class="kj-c">{_esc(c["char"])}</span>'
            f'{badge}<span class="kj-m">{meanings}</span></div>'
            f'<div class="kj-r"><span class="kj-t">on</span>{on}</div>'
            f'<div class="kj-r"><span class="kj-t">kun</span>{kun}</div></div>')
    return (f'<div class="kj-list"><div class="kj-title">Kanji 漢字 '
            f'<span class="kj-note">(highlighted = used here)</span></div>'
            f'<div class="kj-cards">{"".join(out)}</div></div>')


def _back_sheet(en, extra=""):
    """BM back side: the matched published English page, plus an 'Extra' column
    (the per-page Kanji summary)."""
    left = (f'<img src="{en}">' if en
            else '<div style="color:#aaa">(no matched English page)</div>')
    return (f'<div class="images back">'
            f'<div class="col">{left}</div>'
            f'<div class="col extra">{extra}</div></div>')


def _dialog(dialog):
    lines = "".join(
        f'<div class="line"><div class="ja">{d["furigana"]}</div>'
        f'<div class="en">{_esc(d.get("en", ""))}</div></div>'
        for d in dialog
    ) or '<div class="line" style="color:#aaa">—</div>'
    return f'<div class="dialog">{lines}</div>'


def _page_sections(page, original_dir: Path, back="dialogue"):
    """Two sheets per manga page. The front is always [JP | Clean]; the back
    depends on mode:
      "dialogue" — furigana + English translation lines (normal pipeline).
      "en_extra" — matched English page + a blank 'Extra' column (BM mode).
    """
    images = _images(_data_uri(original_dir / page["filename"]),
                     _data_uri(page["cleaned_path"]) if page["cleaned_path"] else "")
    out = f'<section class="page images-sheet">{images}</section>'
    if back == "dialogue":
        out += f'<section class="page dialog-sheet">{_dialog(page["dialog"])}</section>'
    elif back == "en_extra":
        en = _data_uri(page["en_path"]) if page.get("en_path") else ""
        extra = _kanji_cards(page.get("kanji", []))
        out += f'<section class="page back-sheet">{_back_sheet(en, extra)}</section>'
    return out


def _exercise_pages(ex):
    """Render each exercise as a page pair: the worksheet (front, stretched to
    fill the page) immediately followed by its solution (back). This replaces the
    old "all worksheets, then all answers" appendix so the learner can self-check
    one exercise at a time by flipping the sheet."""
    answers = {a["title"]: a for a in ex.get("answers", [])}
    out = []
    for s in ex["sections"]:
        instr = f'<div class="instr">{s.get("instructions", "")}</div>' if s.get("instructions") else ""
        wl = '<div class="wl"></div>' * s.get("write", 0)
        items = "".join(f'<li class="item">{it}{wl}</li>' for it in s["items"])
        layout = "grid" if len(s["items"]) > 10 else "list"
        cols = f' col{s["cols"]}' if s.get("cols") else ""
        out.append(f'<section class="ex worksheet page"><h1>{s["title"]}</h1>{instr}'
                   f'<ol class="{layout}{cols} fill">{items}</ol></section>')
        a = answers.get(s["title"])
        if a:
            aitems = "".join(f'<li class="item">{it}</li>' for it in a["items"])
            out.append(f'<section class="ex answers page">'
                       f'<h1>{s["title"]} <span class="sol">解答</span></h1>'
                       f'<ol class="grid">{aitems}</ol></section>')
    return "".join(out)


def _questions_section(questions):
    # The "final section with questions about what happens" (CLAUDE.md), with
    # writing space; the answer key for these is appended after the exercise key.
    items = "".join(
        f'<li class="item"><span class="qn">{i}.</span> {_esc(q["q"])}<div class="write"></div></li>'
        for i, q in enumerate(questions, 1)
    )
    return ('<section class="ex q worksheet page"><h1>Comprehension 内容理解</h1>'
            '<div class="instr">Answer in English or Japanese.</div>'
            f'<ol class="list fill">{items}</ol></section>')


def _question_answers(questions):
    items = "".join(
        f'<li class="item"><span class="qn">{i}.</span> {_esc(q["q"])} &mdash; {_esc(q["a"])}</li>'
        for i, q in enumerate(questions, 1)
    )
    return ('<section class="ex answers page"><h1>Comprehension answers 解答</h1>'
            f'<ol>{items}</ol></section>')


def _meta_section(meta):
    """Build-info colophon: commit, RNG seed, settings, environment (debug aid)."""
    s = meta.get("settings", {})
    rows = [
        ("Generated", meta.get("generated", "")),
        ("Commit", meta.get("commit", "")),
        ("Seed", meta.get("seed", "")),
        ("Chapter", s.get("chapter", "")),
        ("Pages", s.get("pages", "")),
        ("LLM", str(s.get("model")) if s.get("with_llm") else "off"),
        ("Reuse cache", "yes" if s.get("reuse") else "no"),
        ("Python", meta.get("python", "")),
        ("Platform", meta.get("platform", "")),
    ]
    body = "".join(
        f'<div class="row"><span class="k">{_esc(str(k))}</span>'
        f'<span class="v">{_esc(str(v))}</span></div>'
        for k, v in rows if v not in ("", None)
    )
    return f'<section class="page colophon"><h1>Build info</h1><div class="meta">{body}</div></section>'


def _wrap(inner, meta=None):
    generator = (f"<meta name='generator' content='manga-to-workbook "
                 f"{_esc(meta.get('commit', ''))}'>" if meta else "")
    return (f"<html><head><meta charset='utf-8'>{generator}<style>{CSS}</style></head>"
            f"<body>{inner}</body></html>")


def render_html(workbook: dict, original_dir, back="dialogue", sections=None):
    """Build the workbook as a self-contained HTML string — the exact markup the
    PDF is made from, so it doubles as a faithful print preview.

    `sections` toggles the back-matter blocks (default: all on, preserving the
    normal output): {"vocab": bool, "exercises": bool}. Comprehension shows
    whenever workbook["questions"] is present.
    """
    original_dir = Path(original_dir)
    s = {"vocab": True, "exercises": True, **(sections or {})}
    # Manga first (front [JP|Clean] + a back sheet per page, see _page_sections),
    # then the vocabulary summary, then the exercises and answer-key appendix.
    body = [_page_sections(p, original_dir, back=back)
            for p in workbook["pages"]]
    if s["vocab"] and workbook.get("summary_vocab"):
        body.append(_summary_section(workbook["summary_vocab"]))
    if workbook.get("grammar"):
        body.append(_grammar_section(workbook["grammar"]))
    ex = workbook.get("exercises") if s["exercises"] else None
    questions = workbook.get("questions")
    # Each worksheet is followed immediately by its own solution (front/back),
    # one exercise per page — not a worksheet block then a separate answer block.
    if ex and ex.get("sections"):
        body.append(_exercise_pages(ex))
    if questions:
        body.append(_questions_section(questions))
        body.append(_question_answers(questions))
    meta = workbook.get("meta")
    if meta:
        body.append(_meta_section(meta))
    return _wrap("".join(body), meta)


def render_pdf(workbook: dict, original_dir, out_pdf, back="dialogue", sections=None):
    HTML(string=render_html(workbook, original_dir, back, sections)).write_pdf(str(out_pdf))
    return out_pdf
