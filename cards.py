# -*- coding: utf-8 -*-
"""بطاقات صور أبيض/أسود مرتّبة (بروفايل / قوائم بصور المستخدمين) — Pillow فقط.

- التشكيل العربي: Raqm لو متوفر (libfribidi)، وإلا arabic-reshaper + python-bidi (بـ requirements.txt).
- الخط: assets/fonts/DejaVuSans*.ttf (مرفق، ترخيص حر).
- كل دالة ترجع JPEG bytes. أي فشل = استثناء، والمستدعي يرسل النص بدل الصورة.
"""
import io
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, features

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
W = 1080
PAD = 48

# ثيم أبيض/أسود
BG1, BG2 = (0, 0, 0), (18, 18, 18)
PANEL, TILE, LINE = (10, 10, 10), (22, 22, 22), (62, 62, 62)
TEXT, MUTED, DIM = (255, 255, 255), (150, 150, 150), (96, 96, 96)

_cmap_cache = {}


def _cmap():
    """مجموعة الحروف الموجودة فعلياً بالخط المرفق (fontTools لو متوفر، وإلا None)."""
    if "v" not in _cmap_cache:
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(str(FONT_DIR / "DejaVuSans.ttf"), lazy=True)
            _cmap_cache["v"] = frozenset(f.getBestCmap())
            f.close()
        except Exception:
            _cmap_cache["v"] = None
    return _cmap_cache["v"]


_BAD_CAT = {"So", "Sk", "Cf", "Cs", "Co", "Cn", "Cc"}


def clean(text):
    """يحوّل الخطوط المزخرفة (𝓐 ａ Ⓐ ﷲ…) لحروف عادية (NFKC) ويحذف اللي ما يدعمه الخط (ايموجي/رموز)
    بدل ما يطلع مستطيل. ما يلمس العربي ولا التشكيل."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    cm = _cmap()
    out = []
    for ch in text:
        if ch in "\n\t":
            out.append(" ")
        elif ch.isspace():
            out.append(" ")
        elif unicodedata.category(ch) == "Cf":
            continue                 # أحرف تحكم/عرض صفري (ZWJ…) تخرّب التشكيل وما تنرسم
        elif cm is not None:
            if ord(ch) in cm:
                out.append(ch)
        elif ord(ch) <= 0xFFFF and unicodedata.category(ch) not in _BAD_CAT:
            out.append(ch)
    return re.sub(r" {2,}", " ", "".join(out)).strip()


_ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
RAQM = features.check("raqm")
_fonts = {}


def _font(size, bold=False):
    key = (size, bold, RAQM)
    if key not in _fonts:
        path = FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
        engine = ImageFont.Layout.RAQM if RAQM else ImageFont.Layout.BASIC
        _fonts[key] = ImageFont.truetype(str(path), size, layout_engine=engine)
    return _fonts[key]


def shape(text):
    """نص جاهز للرسم. مع Raqm يرجع كما هو، وبدونه تشكيل + ترتيب بصري."""
    text = clean(text)
    if RAQM or not _ARABIC.search(text):
        return text
    import arabic_reshaper
    try:
        from bidi import get_display          # python-bidi >= 0.5
    except ImportError:
        from bidi.algorithm import get_display    # الإصدارات القديمة
    return get_display(arabic_reshaper.reshape(text))


def width(text, font):
    return font.getlength(shape(text))


def wrap(text, font, max_w, max_lines):
    lines, cur = [], ""
    for w in str(text or "").split():
        t = (cur + " " + w).strip()
        if width(t, font) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fit(lines[-1] + "…", font, max_w)
    return lines


def fit(text, font, max_w):
    text = str(text or "")
    if width(text, font) <= max_w:
        return text
    while text and width(text + "…", font) > max_w:
        text = text[:-1]
    return text + "…"


def abbr(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "—"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 10_000:
        return f"{n / 1000:.1f}K".replace(".0K", "K")
    return f"{n:,}"


def _text(d, xy, text, font, fill, anchor="la"):
    d.text(xy, shape(text), font=font, fill=fill, anchor=anchor)


def _gradient(size, c1, c2, vertical=False):
    w, h = size
    base, top = Image.new("RGB", size, c1), Image.new("RGB", size, c2)
    mask = Image.linear_gradient("L")
    mask = mask.resize((w, h)) if vertical else ImageOps.mirror(mask.rotate(90, expand=True).resize((w, h)))
    return Image.composite(top, base, mask)


def _canvas(height, brand=""):
    img = _gradient((W, height), BG1, BG2, vertical=True)
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((28, 28, W - 28, height - 28), 36, fill=PANEL + (245,), outline=LINE, width=2)
    mark = clean(brand)
    if mark:   # علامة مائية خفيفة (طبقة شفافة منفصلة، الألفا ما يشتغل مباشرة مع النص)
        layer = Image.new("RGBA", (W, height), (0, 0, 0, 0))
        _text(ImageDraw.Draw(layer), (W / 2, height / 2), mark, _font(110, True), (255, 255, 255, 22), "mm")
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
        d = ImageDraw.Draw(img, "RGBA")
    img.paste(_gradient((W - 60, 8), (255, 255, 255), (70, 70, 70)), (30, 32))
    return img, ImageDraw.Draw(img, "RGBA")


def _chip(d, right, y, text, solid=False):
    font = _font(24, True)
    w = int(width(text, font)) + 34
    if solid:
        d.rounded_rectangle((right - w, y, right, y + 44), 22, fill=TEXT)
    else:
        d.rounded_rectangle((right - w, y, right, y + 44), 22, fill=TILE, outline=(200, 200, 200), width=2)
    _text(d, (right - w / 2, y + 22), text, font, (0, 0, 0) if solid else TEXT, "mm")
    return right - w - 12


def _tile(d, x, y, w, h, value, label, strong=False):
    d.rounded_rectangle((x, y, x + w, y + h), 24, fill=TEXT if strong else TILE, outline=LINE, width=2)
    _text(d, (x + w / 2, y + h * 0.42), value, _font(54, True), (0, 0, 0) if strong else TEXT, "mm")
    _text(d, (x + w / 2, y + h * 0.80), label, _font(24), (60, 60, 60) if strong else MUTED, "mm")


def _footer(d, height, brand, note=""):
    y = height - 74
    d.line((PAD + 10, y - 14, W - PAD - 10, y - 14), fill=LINE, width=2)
    mark = clean(brand)
    left = f"© {datetime.now().year} {mark}".strip()
    _text(d, (PAD + 10, y + 10), left, _font(22, True), MUTED, "lm")
    _text(d, (PAD + 10 + width(left, _font(22, True)) + 16, y + 10), "جميع الحقوق محفوظة", _font(20), DIM, "lm")
    stamp = (note + "  ·  " if note else "") + datetime.now().strftime("%Y-%m-%d %H:%M")
    _text(d, (W - PAD - 10, y + 10), stamp, _font(20), DIM, "rm")


def _jpeg(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92, optimize=True)
    return buf.getvalue()


def avatar_image(data, size, initial="?", ring=6):
    """صورة دائرية بإطار أبيض. بدون صورة = دائرة رمادية فيها الحرف الأول."""
    full = size + ring * 2
    out = Image.new("RGBA", (full, full), (0, 0, 0, 0))
    m = Image.new("L", (full, full), 0)
    ImageDraw.Draw(m).ellipse((0, 0, full - 1, full - 1), fill=255)
    out.paste(Image.new("RGBA", (full, full), (255, 255, 255, 255)), (0, 0), m)
    face = None
    if data:
        try:
            face = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), (size, size), Image.LANCZOS)
        except Exception:
            face = None
    if face is None:
        face = Image.new("RGB", (size, size), (38, 38, 38))
        ImageDraw.Draw(face).text((size / 2, size / 2), (initial or "?")[:1].upper(),
                                  font=_font(max(14, int(size * 0.5)), True), fill=TEXT, anchor="mm")
    fm = Image.new("L", (size, size), 0)
    ImageDraw.Draw(fm).ellipse((0, 0, size - 1, size - 1), fill=255)
    out.paste(face, (ring, ring), fm)
    return out


def fetch_images(urls, timeout=6, max_bytes=400_000, workers=8):
    """ينزّل صور (أفتارات) بالتوازي. يرجع {url: bytes}؛ اللي يفشل ينتخطى."""
    import requests

    def one(u):
        try:
            r = requests.get(u, timeout=timeout, stream=True, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200:
                return u, None
            data = r.raw.read(max_bytes + 1, decode_content=True)
            return u, (data if len(data) <= max_bytes else None)
        except Exception:
            return u, None

    urls = [u for u in dict.fromkeys(urls) if u]
    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return {u: b for u, b in ex.map(one, urls) if b}


def profile_card(user, brand="", avatar=None):
    """بطاقة بروفايل: صورة المستخدم + اسم + حالة + منشورات/متابعين/يتابع."""
    u = user or {}
    username = u.get("username") or "—"
    name = clean(u.get("full_name")) or username
    bio = (u.get("biography") or "").strip()
    bio_lines = wrap(bio, _font(28), W - 2 * PAD - 20, 4) if bio else []
    height = 340 + (44 if u.get("category") else 0) + max(len(bio_lines), 1) * 42 + 290
    img, d = _canvas(height, brand)
    right = W - PAD - 10
    av = avatar_image(avatar, 188, username)
    img.paste(av, (right - av.size[0], 84), av)
    d = ImageDraw.Draw(img, "RGBA")
    tx = right - av.size[0] - 28
    _text(d, (tx, 116), fit(name, _font(50, True), tx - PAD - 20), _font(50, True), TEXT, "ra")
    _text(d, (tx, 184), "@" + username, _font(32), MUTED, "ra")
    cx = tx
    if u.get("is_verified"):
        cx = _chip(d, cx, 236, "موثّق", solid=True)
    cx = _chip(d, cx, 236, "حساب خاص" if u.get("is_private") else "حساب عام", solid=bool(u.get("is_private")))
    atype = {1: "شخصي", 2: "تجاري", 3: "صانع محتوى"}.get(u.get("account_type")) or \
        ("احترافي" if u.get("is_business") else "")
    if atype:
        _chip(d, cx, 236, atype)
    y = 316
    if u.get("category"):
        _text(d, (right, y), str(u["category"]), _font(26, True), MUTED, "ra")
        y += 44
    for ln in bio_lines or ["—"]:
        _text(d, (right, y), ln, _font(28), TEXT if bio_lines else DIM, "ra")
        y += 42
    ty = y + 30
    tw = (W - 2 * PAD - 20 - 2 * 20) // 3
    x0 = PAD + 10
    for i, (val, label, strong) in enumerate(((u.get("following_count"), "يتابع", False),
                                              (u.get("follower_count"), "متابِعون", True),
                                              (u.get("media_count"), "منشورات", False))):
        _tile(d, x0 + i * (tw + 20), ty, tw, 150, abbr(val), label, strong)
    _footer(d, height, brand, "تقرير حساب")
    return _jpeg(img)


def _row(r):
    if isinstance(r, str):
        return {"text": r}
    if isinstance(r, dict):
        return r
    return {"text": r[0], "sub": r[1] if len(r) > 1 else ""}


def list_card(title, subtitle, rows, stats=(), brand="", page=None, pages=None, cols=2, per_col=10, note="",
              empty="ما في أحد"):
    """بطاقة قائمة: عنوان + مربعات أرقام + صفوف (صورة المستخدم + @اسم + الاسم الكامل). rows: نص | (نص، فرعي) | dict
    dict: text, sub, avatar(bytes)"""
    rows = [_row(r) for r in rows][:cols * per_col]
    nrows = max(1, -(-len(rows) // cols)) if rows else 1
    row_h = 84
    stat_h = 150 if stats else 0
    height = 250 + (stat_h + 30 if stats else 0) + nrows * row_h + 130
    img, d = _canvas(height, brand)
    right = W - PAD - 10
    _text(d, (right, 84), fit(title, _font(54, True), W - 2 * PAD - 20), _font(54, True), TEXT, "ra")
    if subtitle:
        _text(d, (right, 160), fit(subtitle, _font(28), W - 2 * PAD - 20), _font(28), MUTED, "ra")
    y = 220
    if stats:
        n = len(stats)
        tw = (W - 2 * PAD - 20 - (n - 1) * 20) // n
        for i, s in enumerate(stats):
            val, label = s[0], s[1]
            _tile(d, PAD + 10 + (n - 1 - i) * (tw + 20), y, tw, stat_h, str(val), label, bool(len(s) > 2 and s[2]))
        y += stat_h + 30
    cw = (W - 2 * PAD - 20 - (cols - 1) * 18) // cols
    base = ((page or 1) - 1) * cols * per_col
    for i, r in enumerate(rows):
        col, row = divmod(i, nrows)
        x_right = right - col * (cw + 18)
        x_left, ry = x_right - cw, y + row * row_h
        d.rounded_rectangle((x_left, ry, x_right, ry + row_h - 10), 20, fill=TILE, outline=LINE, width=1)
        av = avatar_image(r.get("avatar"), 52, str(r.get("text", "")).lstrip("@"), ring=3)
        img.paste(av, (x_right - 14 - av.size[0], ry + (row_h - 10 - av.size[1]) // 2), av)
        d = ImageDraw.Draw(img, "RGBA")
        tx = x_right - 14 - av.size[0] - 14
        maxw = tx - (x_left + 62)
        two = bool(r.get("sub"))
        _text(d, (tx, ry + (24 if two else 37)), fit(r.get("text", ""), _font(26, True), maxw),
              _font(26, True), TEXT, "rm")
        if two:
            _text(d, (tx, ry + 51), fit(r["sub"], _font(20), maxw), _font(20), MUTED, "rm")
        _text(d, (x_left + 30, ry + (row_h - 10) / 2), str(base + i + 1), _font(20, True), DIM, "mm")
    if not rows:
        _text(d, (W / 2, y + 40), empty, _font(34, True), TEXT, "mm")
    pg = f"صفحة {page}/{pages}" if page and pages and pages > 1 else ""
    _footer(d, height, brand, " · ".join(x for x in (note, pg) if x))
    return _jpeg(img)


def stat_card(title, subtitle="", stats=(), rows=(), avatar=None, initial="?", brand="", note="", empty=""):
    """بطاقة عامة (رصيد/يومي/مهام/متجر/تحليل): رأس + صورة اختيارية + مربعات أرقام + صفوف.
    stats: (قيمة، عنوان[، مميّز]) حتى 4. rows: نص | dict(text, value, sub, progress 0..1)."""
    stats = list(stats)[:4]
    rows = [_row(r) for r in rows][:14]
    head_h = 230
    stat_h = 150 if stats else 0
    row_h = 78
    height = head_h + (stat_h + 30 if stats else 0) + max(len(rows), 1 if empty else 0) * row_h + 150
    img, d = _canvas(height, brand)
    right = W - PAD - 10
    tx = right
    if avatar is not None or initial:
        av = avatar_image(avatar, 150, initial)
        img.paste(av, (right - av.size[0], 70), av)
        d = ImageDraw.Draw(img, "RGBA")
        tx = right - av.size[0] - 28
    _text(d, (tx, 96), fit(title, _font(50, True), tx - PAD - 20), _font(50, True), TEXT, "ra")
    if subtitle:
        _text(d, (tx, 168), fit(subtitle, _font(28), tx - PAD - 20), _font(28), MUTED, "ra")
    y = head_h
    if stats:
        n = len(stats)
        tw = (W - 2 * PAD - 20 - (n - 1) * 20) // n
        for i, s in enumerate(stats):
            _tile(d, PAD + 10 + (n - 1 - i) * (tw + 20), y, tw, stat_h, str(s[0]), s[1], bool(len(s) > 2 and s[2]))
        y += stat_h + 30
    left = PAD + 10
    for r in rows:
        d.rounded_rectangle((left, y, right, y + row_h - 10), 20, fill=TILE, outline=LINE, width=1)
        two = bool(r.get("sub"))
        has_bar = r.get("progress") is not None
        ty = y + ((26 if (two or has_bar) else 34))
        val = str(r.get("value", ""))
        vw = int(width(val, _font(28, True))) + 20 if val else 0
        if val:
            _text(d, (left + 24, ty), val, _font(28, True), TEXT, "lm")
        _text(d, (right - 22, ty), fit(r.get("text", ""), _font(28, True), right - left - vw - 60),
              _font(28, True), TEXT, "rm")
        if two:
            _text(d, (right - 22, y + 55), fit(r["sub"], _font(20), right - left - 60), _font(20), MUTED, "rm")
        if has_bar:
            bx0, bx1, by = left + 24, right - 22, y + 54
            d.rounded_rectangle((bx0, by, bx1, by + 8), 4, fill=LINE)
            p = max(0.0, min(1.0, float(r["progress"])))
            if p > 0:
                d.rounded_rectangle((bx1 - (bx1 - bx0) * p, by, bx1, by + 8), 4, fill=TEXT)
        y += row_h
    if not rows and empty:
        _text(d, (W / 2, y + 40), empty, _font(34, True), TEXT, "mm")
    _footer(d, height, brand, note)
    return _jpeg(img)
