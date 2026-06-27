"""Blank 'practice' page for the BM bilingual source by whiting out the OCR
bounding boxes on the original JP page — no pcleaner / GPU needed.

The BM box coords are already scaled to the real image by the caller (bm.py);
here we just paint a white rectangle, with a little padding, over each one."""
from pathlib import Path

from PIL import Image, ImageDraw


def erase_boxes(src_image, boxes_xyxy, out_path, pad=3):
    """boxes_xyxy: iterable of (x1, y1, x2, y2) in the source image's pixel space.
    Writes a copy of `src_image` with each box painted white to `out_path`."""
    img = Image.open(src_image).convert("RGB")
    draw = ImageDraw.Draw(img)
    for x1, y1, x2, y2 in boxes_xyxy:
        draw.rectangle([x1 - pad, y1 - pad, x2 + pad, y2 + pad], fill="white")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path
