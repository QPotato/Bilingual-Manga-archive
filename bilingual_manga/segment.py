"""Detect story-chapter divisions inside a BM volume from its OCR.

BM's unit of granularity is the volume; the page OCR, however, carries Japanese
chapter markers (第N話 / 第N章). A chapter *splash* page shows exactly one such
marker (the volume's table-of-contents page shows several), so the splash pages
give us chapter boundaries — which lets workbooks/exercises scope per chapter
instead of per 200-page volume.

Heuristic and Japanese-specific. To stay robust against OCR garble (a misread
第78話 right after chapter 4 would otherwise poison the sequence), we don't trust
markers individually: we take the *longest increasing chain* of single-marker
pages with bounded gaps, which discards lone outliers in favour of the real,
sequential run of chapters.
"""
import re

_MARK = re.compile(r"第\s*([０-９0-9一二三四五六七八九十百]+)\s*[話章]")
_KANJI = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
          "八": 8, "九": 9, "十": 10, "百": 100}


def _to_int(s):
    s = s.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if s.isdigit():
        return int(s)
    if s in _KANJI:
        return _KANJI[s]
    if "十" in s:  # simple 十 / 十N / N十 / N十N, enough for chapter counts
        a, _, b = s.partition("十")
        return (_KANJI.get(a, 1) if a else 1) * 10 + (_KANJI.get(b, 0) if b else 0)
    return None


def _markers_on(bubbles):
    nums = set()
    for b in bubbles:
        m = _MARK.search("".join(b.get("lines", [])))
        if m:
            nums.add(_to_int(m.group(1)))
    nums.discard(None)
    return nums


def _longest_chain(cands, max_gap):
    """cands: [(page_key, chapter_n)] in page order. Return the subset forming the
    longest strictly-increasing chain whose consecutive gaps are within max_gap."""
    if not cands:
        return []
    n = len(cands)
    best = [1] * n
    prev = [-1] * n
    for i in range(n):
        for j in range(i):
            d = cands[i][1] - cands[j][1]
            if 0 < d <= max_gap and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    end = max(range(n), key=lambda i: (best[i], i))  # longest; tie -> later end
    chain = []
    i = end
    while i != -1:
        chain.append(cands[i])
        i = prev[i]
    return chain[::-1]


def segment_volume(ocr, max_gap=4):
    """ocr: {page_key: [bubble,...]} for one volume. Returns::

        {"chapters": [{"n", "start", "end"}],   # page keys, end inclusive
         "front_matter": [page_key, ...],       # pages before the first chapter
         "empty_pages": [page_key, ...]}         # 0 OCR bubbles -> no vocabulary

    An empty ``chapters`` (one-shot / no markers) means "treat the whole volume
    as a single chapter".
    """
    keys = sorted(ocr.keys())
    empty = [k for k in keys if not ocr[k]]

    cands = []
    for k in keys:
        nums = _markers_on(ocr[k])
        if len(nums) == 1:          # splash page (ToC has several markers)
            cands.append((k, next(iter(nums))))
    starts = _longest_chain(cands, max_gap)

    chapters = []
    for i, (n, start) in enumerate((n, k) for k, n in starts):
        nxt = starts[i + 1][0] if i + 1 < len(starts) else None
        end = keys[keys.index(nxt) - 1] if nxt is not None else keys[-1]
        chapters.append({"n": n, "start": start, "end": end})
    front = [k for k in keys if not starts or k < starts[0][0]]
    return {"chapters": chapters, "front_matter": front, "empty_pages": empty}
