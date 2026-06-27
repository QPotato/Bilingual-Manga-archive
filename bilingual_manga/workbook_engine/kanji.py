"""Per-page Kanji summary cards: each kanji's English meaning + on/kun readings,
with the reading(s) used in this page's context highlighted.

Data comes from jamdict's KanjiDic2 (already a dependency). The in-context reading
is found with the project's furigana splitter plus KanjiDic-constrained matching:
exact for single-kanji + okurigana tokens (the common verb/adjective case), with a
substring fallback for multi-kanji compounds.
"""
from functools import lru_cache

import jaconv

from .furigana import is_kanji, split_furigana

_jam = None
_OLD2N = {4: 5, 3: 4, 2: 2, 1: 1}  # KanjiDic pre-2010 level -> modern N (N3 lost)
_VOICE = str.maketrans("かきくけこさしすせそたちつてとはひふへほ",
                       "がぎぐげござじずぜぞだぢづでどばびぶべぼ")


def _j():
    global _jam
    if _jam is None:
        from jamdict import Jamdict
        _jam = Jamdict()
    return _jam


@lru_cache(maxsize=8192)
def card(ch):
    """KanjiDic2 entry for one kanji: {char, meanings, on[hira], kun, n} or None."""
    try:
        res = _j().lookup(ch)
    except Exception:
        return None
    if not res.chars:
        return None
    c = res.chars[0]
    on, kun = [], []
    for g in c.rm_groups:
        on += [jaconv.kata2hira(r.value) for r in g.on_readings]
        kun += [r.value for r in g.kun_readings]
    try:
        n = _OLD2N.get(int(getattr(c, "jlpt", None)))
    except (TypeError, ValueError):
        n = None
    return {"char": ch, "meanings": c.meanings(english_only=True),
            "on": on, "kun": kun, "n": n}


def _kun_kana(kun):
    """Full hiragana of a kun entry, dot and -markers removed (た.べる -> たべる)."""
    return kun.replace(".", "").strip("-").strip()


def _kun_stem(kun):
    """The kanji-covered part of a kun reading (た.べる -> た)."""
    return kun.split(".")[0].strip("-").strip()


def _variants(r):
    """A reading plus plausible surface forms: rendaku (voiced first kana) and
    sokuon (final geminate)."""
    out = {r, r.translate(_VOICE)}
    if r and r[-1] in "つちくき":
        out.add(r[:-1] + "っ")
    return {v for v in out if v}


def _loose(c, core):
    """Substring match of a kanji's readings against a (compound) core reading."""
    hit = set()
    for k in c["kun"]:
        if any(v in core for v in _variants(_kun_stem(k))):
            hit.add(k)
    for o in c["on"]:
        if any(v in core for v in _variants(o)):
            hit.add(o)
    return hit


def _accumulate(surface, reading, used):
    """Add the KanjiDic readings that ``surface``/``reading`` uses into ``used``
    (a {kanji: set(reading_string)} map)."""
    parts = split_furigana(surface, reading)
    for i, (chunk, ruby) in enumerate(parts):
        if ruby is None:
            continue
        kanji = [x for x in chunk if is_kanji(x)]
        if len(kanji) == 1:
            ch = kanji[0]
            c = card(ch)
            if not c:
                continue
            # okurigana = the kana run immediately after this single kanji
            oku = parts[i + 1][0] if i + 1 < len(parts) and parts[i + 1][1] is None else ""
            full = ruby + oku
            hit = set()
            for k in c["kun"]:
                if _kun_kana(k) == full or (not oku and _kun_stem(k) == ruby):
                    hit.add(k)
            for o in c["on"]:
                if o == ruby:
                    hit.add(o)
            used.setdefault(ch, set()).update(hit or _loose(c, ruby))
        else:
            for ch in kanji:                       # compound: substring per kanji
                c = card(ch)
                if c:
                    used.setdefault(ch, set()).update(_loose(c, ruby))


def page_kanji(dialog, limit=12):
    """dialog: list of {"tokens": [{"s", "r"}, ...]}. Returns up to ``limit`` kanji
    cards, hardest (highest JLPT) first, each with a ``context`` set of the reading
    strings used on this page."""
    used, order = {}, []
    for d in dialog:
        for t in d.get("tokens", []):
            s, r = t.get("s", ""), t.get("r", "")
            if not s or not any(is_kanji(x) for x in s):
                continue
            seen = set(used)
            _accumulate(s, r, used)
            for ch in used:
                if ch not in seen:
                    order.append(ch)

    # context as a sorted list (JSON-serialisable; render only does membership).
    cards = [dict(card(ch), context=sorted(used[ch])) for ch in order if card(ch)]
    appear = {ch: i for i, ch in enumerate(order)}
    # Hardest first: lower N = harder; unknown N treated as hardest (rank -1).
    cards.sort(key=lambda c: (c["n"] if c["n"] is not None else -1, appear[c["char"]]))
    return cards[:limit]
