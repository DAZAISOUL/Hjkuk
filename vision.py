# -*- coding: utf-8 -*-
"""vision.py — مساعدات الصور للذكاء: تنزيل صورة بأمان، تصغيرها، وتحويل ناتج التوليد إلى JPEG."""
import io
import logging

import requests

log = logging.getLogger("vision")
MAX_BYTES = 8 * 1024 * 1024


def fetch_image(url, max_side=1280, max_bytes=MAX_BYTES, timeout=(8, 25)):
    """ينزّل صورة ويرجّع ("image/jpeg", bytes) مصغّرة، أو None عند أي فشل. رابط https فقط."""
    if not url or not str(url).startswith("https://"):
        return None
    try:
        with requests.get(url, stream=True, timeout=timeout) as r:
            r.raise_for_status()
            buf, size = io.BytesIO(), 0
            for chunk in r.iter_content(128 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    return None
                buf.write(chunk)
        return to_jpeg(buf.getvalue(), max_side)
    except Exception as e:
        log.warning("fetch_image: %s", e.__class__.__name__)
        return None


def to_jpeg(data, max_side=1280):
    """bytes أي صيغة → ("image/jpeg", bytes) بحد أقصى للضلع. None إذا ماكو صورة صالحة."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        if im.mode != "RGB":
            im = im.convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88)
        return "image/jpeg", out.getvalue()
    except Exception as e:
        log.warning("to_jpeg: %s", e.__class__.__name__)
        return None


IMG_CMD_RE = (r"^(?:انشئ|أنشئ|انشي|سوي|اسوي|سويلي|ارسم|ارسملي|صمم|ولد|ولّد|generate|draw|imagine|create)\s+"
              r"(?:لي\s+|لنا\s+|me\s+)?(?:صورة|صوره|رسمة|رسمه|لوحة|image|picture|pic)\b\s*(.*)$")
GROUP_WORDS = ("الاعضاء", "الأعضاء", "اعضاء", "أعضاء", "الكروب", "القروب", "المجموعة", "الگروب", "الشلة", "الشله")
