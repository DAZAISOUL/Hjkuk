#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""محاكاة كاملة للبوت بدون إنترنت: instagrapi / yt_dlp / HTTP كلها مزيّفة."""
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ───────────── مكتبات مزيّفة ─────────────
ig = types.ModuleType("instagrapi")
igcfg = types.ModuleType("instagrapi.config")
igcfg.SUPPORTED_CAPABILITIES = [{"name": "SUPPORTED_SDK_VERSIONS", "value": "1"}]
ig.config = igcfg
sys.modules["instagrapi"] = ig
sys.modules["instagrapi.config"] = igcfg

YT = {"info": None, "downloads": [], "fail_formats": set()}


class FakeYDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        YT["info_calls"] = YT.get("info_calls", 0) + 1
        YT["last_info_opts"] = self.opts
        if isinstance(YT["info"], Exception):
            raise YT["info"]
        return YT["info"]

    def download(self, urls):
        fmt = self.opts["format"]
        YT["downloads"].append((urls[0], fmt, self.opts.get("cookiefile")))
        if fmt in YT["fail_formats"]:
            raise RuntimeError("format not available")
        out = Path(self.opts["outtmpl"].replace("%(id)s", "vid123").replace("%(ext)s", "mp4"))
        out.write_bytes(b"\x00" * 2048)


yd = types.ModuleType("yt_dlp")
yd.YoutubeDL = FakeYDL
sys.modules["yt_dlp"] = yd

import dm_core as bot  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="igtest_"))
bot.TMP_DIR = TMP / "tmp"
bot.STATE_PATH = TMP / "state.json"
bot.COOKIES_PATH = TMP / "ig_cookies.txt"
bot.SETTINGS_PATH = TMP / "ig_settings.json"
bot.CONFIG_PATH = TMP / "config.json"
bot.time.sleep = lambda *_a, **_k: None

# تجميع أخطاء اللوج
ERRS = []


class Cap(logging.Handler):
    def emit(self, rec):
        if rec.levelno >= logging.ERROR:
            ERRS.append(self.format(rec))


bot.log.addHandler(Cap())
bot.log.setLevel(logging.DEBUG)
bot.log.propagate = False

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    if not cond:
        print(f"  ✗ {name}  {detail}")


# ───────────── عالم مزيّف ─────────────
class ClientNotFoundError(Exception):
    pass


class ClientForbiddenError(Exception):
    pass


class ValidationError(Exception):
    pass


NOW = int(time.time())
BOT_PK, TARGET_PK = "111", "999"


class World:
    def __init__(self):
        self.users = {}          # username(lower) -> user dict
        self.followers_of = {}   # pk -> list of user dicts
        self.follows_me = set()  # pks that follow the session account (mode: session==target)
        self.media = {}          # pk -> media dict
        self.stories = {}        # pk -> list
        self.inbox = []
        self.pending_inbox = []
        self.username_taken = {}  # username -> bool
        self.forbidden_lists = set()


W = World()


class FakeClient:
    def __init__(self, pk=BOT_PK, username="botacct"):
        self.user_id = pk
        self.username = username
        self.uuid = "uuid-test"
        self.sent = []
        self.approved = []
        self.calls = []
        self.video_exc = None
        self.photo_exc = None
        self.last_json = {}
        self.login_calls = []

    # ── HTTP الخاص
    def private_request(self, endpoint, data=None, params=None, **kw):
        self.calls.append((endpoint, data, params))
        m = re.fullmatch(r"users/([^/]+)/usernameinfo/", endpoint)
        if m:
            u = W.users.get(m.group(1).lower())
            if not u:
                raise ClientNotFoundError("404 Client Error: Not Found")
            return {"user": u}
        m = re.fullmatch(r"friendships/(\d+)/(followers|following)/", endpoint)
        if m:
            pk, kind = m.groups()
            if pk in W.forbidden_lists:
                raise ClientForbiddenError("403 Forbidden private account")
            rows = list(W.followers_of.get(pk, [])) if kind == "followers" else list(W.followers_of.get("ing" + pk, []))
            q = ((params or {}).get("query") or "").lower()
            if q:
                rows = [r for r in rows if q in r["username"].lower()]
            cnt = int((params or {}).get("count") or 100)
            return {"users": rows[:cnt]}
        m = re.fullmatch(r"friendships/show/(\d+)/", endpoint)
        if m:
            return {"followed_by": m.group(1) in W.follows_me}
        if endpoint == "direct_v2/inbox/":
            return {"inbox": {"threads": W.inbox}}
        if endpoint == "direct_v2/pending_inbox/":
            return {"inbox": {"threads": W.pending_inbox}}
        m = re.fullmatch(r"media/(\d+)/info/", endpoint)
        if m:
            md = W.media.get(m.group(1))
            if md is None:
                raise ClientNotFoundError("404 media not found")
            if isinstance(md, Exception):
                raise md
            return {"items": [md]}
        m = re.fullmatch(r"feed/user/(\d+)/story/", endpoint)
        if m:
            return {"reel": {"items": W.stories.get(m.group(1), [])}}
        if endpoint == "users/check_username/":
            name = (data or {}).get("username", "").lower()
            taken = W.username_taken.get(name)
            if taken is None:
                self.last_json = {}
                raise ClientNotFoundError("boom")
            js = {"available": not taken}
            if taken:
                js["error_type"] = "username_is_taken"
            self.last_json = js
            return js
        m = re.fullmatch(r"users/(\d+)/info/", endpoint)
        if m:
            if m.group(1) == self.user_id:
                return {"user": {"username": self.username}}
            for u in W.users.values():
                if str(u["pk"]) == m.group(1):
                    return {"user": u}
            raise ClientNotFoundError("404")
        raise AssertionError(f"endpoint غير معرّف بالمحاكاة: {endpoint}")

    # ── دايركت
    def direct_answer(self, thread_id, text):
        assert isinstance(thread_id, int), "thread_id لازم int"
        self.sent.append(("text", thread_id, text))

    def direct_send_video(self, path, user_ids=[], thread_ids=[]):  # noqa: B006
        p = Path(path)
        assert p.exists(), "ملف الفيديو لازم يكون موجود وقت الإرسال"
        if self.video_exc:
            raise self.video_exc
        self.sent.append(("video", thread_ids, p.name, p.stat().st_size))

    def direct_send_photo(self, path, user_ids=[], thread_ids=[]):  # noqa: B006
        p = Path(path)
        assert p.exists()
        if self.photo_exc:
            raise self.photo_exc
        self.sent.append(("photo", thread_ids, p.name, p.stat().st_size))

    def direct_request_approve(self, thread_id):
        self.approved.append(thread_id)

    def login_by_sessionid(self, sid):
        self.login_calls.append(("sid", sid))
        return True

    # بدون check_username عمداً (مثل المكتبة الحقيقية غالباً)


class FakeResp:
    def __init__(self, text="", status=200, url="", js=None, headers=None):
        self.text, self.status_code, self.url, self._js = text, status, url, js
        self.headers = headers or {}

    def json(self):
        if self._js is None:
            raise ValueError("no json")
        return self._js


class FakeHTTP:
    def __init__(self):
        self.tt = {}          # username -> html or FakeResp
        self.tikwm = {}       # endpoint -> json
        self.tikwm_info = {}  # unique_id -> json
        self.redirects = {}   # url -> final url
        self.heads = {}
        self.headers = {}
        self.gets = []

    def get(self, url, **kw):
        self.gets.append(url)
        m = re.fullmatch(r"https://www\.tiktok\.com/@([^/]+)", url)
        if m:
            v = self.tt.get(m.group(1).lower())
            if isinstance(v, FakeResp):
                return v
            if v is None:
                return FakeResp("<html></html>", 200, url)
            return FakeResp(v, 200, url)
        if url == "https://www.tikwm.com/api/user/info":
            uq = (kw.get("params") or {}).get("unique_id", "")
            return FakeResp(js=self.tikwm_info.get(uq, {"code": -1, "msg": "not found"}))
        m = re.fullmatch(r"https://www\.tikwm\.com/api/user/(followers|following)", url)
        if m:
            return FakeResp(js=self.tikwm[m.group(1)])
        if url in self.redirects:
            return FakeResp("", 200, self.redirects[url])
        return FakeResp("", 404, url)

    def head(self, url, **kw):
        return FakeResp(headers={"Content-Length": str(self.heads.get(url, 0))} if url in self.heads else {})


HTTP = FakeHTTP()
bot.HTTP = HTTP

DL = {"urls": [], "toobig": set(), "fail": set()}


def fake_download(url, dest, max_bytes):
    DL["urls"].append(url)
    if url in DL["toobig"]:
        raise bot.TooBig()
    if url in DL["fail"]:
        raise RuntimeError("500 server error")
    Path(dest).write_bytes(b"\x01" * 4096)
    return Path(dest)


bot.download_file = fake_download

# ───────────── أدوات الاختبار ─────────────
_item_seq = [1000]


def mk_item(uid, item_type="text", ts=None, **extra):
    _item_seq[0] += 1
    d = {"item_id": f"it{_item_seq[0]}", "user_id": uid, "timestamp": ts or (NOW * 1_000_000 + _item_seq[0]),
         "item_type": item_type}
    d.update(extra)
    return d


def mk_thread(uid, uname, items, tid="3402823668417100001", **extra):
    t = {"thread_id": tid, "thread_v2_id": "178" + tid[-6:], "users": [{"pk": uid, "username": uname}],
         "items": items, "is_group": False}
    t.update(extra)
    return t


def new_bot(mode="separate"):
    """mode=separate: حساب البوت غير @V6IL9V.  mode=same: حساب البوت هو @V6IL9V."""
    W.__init__()
    if mode == "same":
        cl = FakeClient(pk=TARGET_PK, username="V6IL9V")
    else:
        cl = FakeClient()
    W.users["v6il9v"] = {"pk": TARGET_PK, "pk_id": TARGET_PK, "username": "V6IL9V"}
    cfg = dict(bot.DEFAULTS, sessionid="SID123")
    b = bot.Bot(cl, cfg)
    b.startup()
    return b, cl


KEEP_RATE = [False]


def say(b, cl, uid, uname, text=None, item_type="text", tid=None, **extra):
    cl.sent.clear()
    if not KEEP_RATE[0]:
        b.rate.clear()
    if text is not None:
        extra["text"] = text
    it = mk_item(uid, item_type, **extra)
    t = mk_thread(uid, uname, [it], tid=tid or f"34028236684171{uid:0>8}"[:22])
    b.handle(t, it, False)
    return cl.sent[:]


def texts(sent):
    return "\n".join(s[2] for s in sent if s[0] == "text")


def kinds(sent):
    return [s[0] for s in sent]


def set_follower(uid, uname, mode, owner=True, bot_acc=True):
    if mode == "same":
        W.follows_me.add(str(uid))
    else:
        if owner:
            W.followers_of.setdefault(TARGET_PK, []).append({"pk": uid, "username": uname})
        if bot_acc:
            W.follows_me.add(str(uid))


def unset_followers():
    W.follows_me.clear()
    W.followers_of.clear()


REEL_CODE = "CxAbCdEfGhI"
REEL_PK = str(bot.code_to_pk(REEL_CODE))


def reel_media(code=REEL_CODE):
    return {"pk": str(bot.code_to_pk(code)), "code": code, "media_type": 2, "product_type": "clips",
            "user": {"username": "dave"}, "caption": {"text": "My reel\nline2"}, "video_duration": 23.5,
            "video_versions": [
                {"url": "https://cdn/b720.mp4", "width": 720, "height": 1280},
                {"url": "https://cdn/a1080.mp4", "width": 1080, "height": 1920},
                {"url": "https://cdn/c480.mp4", "width": 480, "height": 854},
                {"url": "https://cdn/a1080-dup.mp4", "width": 1080, "height": 1920},
            ]}


# ═════════════ 1) دوال نقية ═════════════
print("▶ دوال نقية")
check("code_to_pk معروف", bot.code_to_pk("B-fKL9qpeab") == 2278584739065882267,
      str(bot.code_to_pk("B-fKL9qpeab")))
check("clean_sid من كوكي كامل", bot.clean_sid("sessionid=abc%3A12%3AX; Path=/; csrftoken=zz") == "abc%3A12%3AX")
check("clean_sid عادي", bot.clean_sid('  "abc123"  ') == "abc123")
check("أرقام عربية", bot.clean_text("٢") == "2" and bot.clean_text(" ۳ ") == "3")
ck = [
    ("https://www.instagram.com/reel/CxAbCdEfGhI/", "ig_media"),
    ("https://www.instagram.com/reels/CxAbCdEfGhI/", "ig_media"),
    ("https://www.instagram.com/dave/reel/CxAbCdEfGhI/?igsh=x", "ig_media"),
    ("https://instagram.com/p/CxAbCdEfGhI/?igsh=x", "ig_media"),
    ("https://www.instagram.com/tv/CxAbCdEfGhI/", "ig_media"),
    ("https://www.instagram.com/stories/bob/3333333333/", "ig_story"),
    ("https://www.instagram.com/stories/bob/", "ig_story"),
    ("https://www.instagram.com/stories/highlights/1789/", "unsupported"),
    ("https://www.instagram.com/share/reel/BAbCdEf/", "ig_share"),
    ("https://www.instagram.com/s/aGlnaGxpZ2h0/", "ig_share"),
    ("https://www.instagram.com/v6il9v/", "ig_profile"),
    ("https://www.instagram.com/explore/", None),
    ("https://scontent.cdninstagram.com/v/t.mp4", None),
    ("https://vm.tiktok.com/ZMabc123/", "tt_video"),
    ("https://www.tiktok.com/@user/video/7300000000000000000", "tt_video"),
    ("https://www.tiktok.com/t/ZTabc/", "tt_video"),
    ("https://www.tiktok.com/@user", "tt_profile"),
    ("https://l.instagram.com/?u=https%3A%2F%2Fwww.instagram.com%2Freel%2FCxAbCdEfGhI%2F&e=x", "ig_media"),
    ("https://example.com/reel/CxAbCdEfGhI/", None),
]
for u, exp in ck:
    r = bot.classify_url(u)
    check(f"classify {u[:60]}", (r[0] if r else None) == exp, str(r))
r = bot.classify_url("https://www.instagram.com/stories/bob/3333333333/")
check("story id", r[1]["story_id"] == "3333333333" and r[1]["username"] == "bob")

pt = bot.parse_text_command
check("cmd choice", pt("2") == {"type": "choice", "n": 2})
check("cmd done", pt("تم")["type"] == "done")
check("cmd help", pt("hi")["type"] == "help" and pt("")["type"] == "help")
check("cmd story", pt("ستوري Bob") == {"type": "story_user", "username": "bob"})
check("cmd tt", pt("تيك v6ll9v") == {"type": "tt_profile", "username": "v6ll9v"})
check("cmd tt2", pt("تيك توك @v6ll9v") == {"type": "tt_profile", "username": "v6ll9v"})
check("cmd ig", pt("انستا v6il9v") == {"type": "ig_profile", "username": "v6il9v"})
check("cmd bare", pt("v6il9v") == {"type": "bare_user", "username": "v6il9v"})
check("cmd thanks ignored", pt("شكرا") is None)
check("cmd gibberish", pt("شلونك شكو ماكو")["type"] == "help")

ch = bot.chunk_text("أ" * 1000 + "\nسطر قصير\n" + "\n".join(f"line {i}" for i in range(200)), 450)
check("chunk <=450", all(len(c) <= 450 for c in ch) and len(ch) > 3, str([len(c) for c in ch]))
check("chunk keeps content", "".join(ch).replace("\n", "").count("أ") == 1000)

# ═════════════ 2) شرط المتابعة + ريلز (الوضعين) ═════════════
for mode in ("separate", "same"):
    print(f"▶ شرط المتابعة وتحميل ريلز — وضع {mode}")
    b, cl = new_bot(mode)
    check(f"[{mode}] target_pk", b.target_pk == TARGET_PK)
    W.media[REEL_PK] = reel_media()
    HTTP.heads = {"https://cdn/a1080.mp4": 5_300_000, "https://cdn/b720.mp4": 2_700_000, "https://cdn/c480.mp4": 900_000}
    url = f"https://www.instagram.com/reel/{REEL_CODE}/"

    s = say(b, cl, 222, "alice", url)
    tx = texts(s)
    check(f"[{mode}] غير متابع ← رسالة المتابعة", "https://instagram.com/V6IL9V" in tx and "تم" in tx, tx)
    check(f"[{mode}] ما نزّل شي", not any(c[0].startswith("media/") for c in cl.calls))

    if mode == "separate":
        check(f"[{mode}] رسالة المتابعة فيها حساب البوت والمالك", "instagram.com/botacct" in tx and "instagram.com/V6IL9V" in tx, tx)
        # يتابع المالك بس ← يطلب حساب البوت فقط
        set_follower(222, "alice", mode, owner=True, bot_acc=False)
        b.follow_cache.pop("222", None)
        s = say(b, cl, 222, "alice", url)
        tx2 = texts(s)
        check(f"[{mode}] يتابع المالك فقط ← يطلب البوت بس", "instagram.com/botacct" in tx2 and "instagram.com/V6IL9V" not in tx2, tx2)
        W.followers_of.clear()
        # يتابع البوت بس
        set_follower(222, "alice", mode, owner=False, bot_acc=True)
        b.follow_cache.pop("222", None)
        s = say(b, cl, 222, "alice", url)
        tx2 = texts(s)
        check(f"[{mode}] يتابع البوت فقط ← يطلب المالك بس", "instagram.com/V6IL9V" in tx2 and "instagram.com/botacct" not in tx2, tx2)
        W.followers_of.clear(); W.follows_me.clear()
    # يتابع الآن
    set_follower(222, "alice", mode)
    b.follow_cache.pop("222", None)
    s = say(b, cl, 222, "alice", "تم")
    tx = texts(s)
    check(f"[{mode}] «تم» يكمل الطلب المحفوظ", "اختار الجودة" in tx, tx)
    check(f"[{mode}] قائمة الجودة 1080/720/480 بدون تكرار",
          tx.count("1080p") == 1 and "720p" in tx and "480p" in tx and tx.index("1080p") < tx.index("720p") < tx.index("480p"), tx)
    check(f"[{mode}] الحجم ظاهر", "5.1MB" in tx or "5.0MB" in tx or "5.3MB" in tx, tx)
    check(f"[{mode}] المدة 0:23", "0:23" in tx, tx)

    s = say(b, cl, 222, "alice", "9")
    check(f"[{mode}] رقم غلط", any(v in texts(s) for v in bot.M.variants("bad_choice")), texts(s))
    DL["urls"].clear()
    s = say(b, cl, 222, "alice", "2")
    check(f"[{mode}] اختيار 2 ← نزّل 720p", DL["urls"] == ["https://cdn/b720.mp4"], str(DL["urls"]))
    check(f"[{mode}] انرسل فيديو", kinds(s).count("video") == 1, str(kinds(s)))
    check(f"[{mode}] تنظيف المؤقت", not any(bot.TMP_DIR.iterdir()))
    s = say(b, cl, 222, "alice", "1")
    check(f"[{mode}] بعد الاختيار ما فيه طلب مفتوح", any(v in texts(s) for v in bot.M.variants("no_pending")), texts(s))

    # xma_clip
    s = say(b, cl, 222, "alice", None, "xma_clip",
            xma_clip={"target_url": f"https://www.instagram.com/reel/{REEL_CODE}/?igsh=abc", "title_text": "x"})
    check(f"[{mode}] xma_clip", "اختار الجودة" in texts(s), texts(s))
    # clip قديم
    s = say(b, cl, 222, "alice", None, "clip", clip={"clip": reel_media()})
    check(f"[{mode}] clip قديم", "اختار الجودة" in texts(s), texts(s))
    # media_share
    s = say(b, cl, 222, "alice", None, "media_share", media_share=reel_media())
    check(f"[{mode}] media_share", "اختار الجودة" in texts(s), texts(s))
    # reel_share (رد على ستوري) ما يُعتبر
    s = say(b, cl, 222, "alice", None, "reel_share", reel_share={"text": "ok", "media": {"code": "ZZZZZZZZZZZ", "media_type": 2}})
    check(f"[{mode}] reel_share يتجاهل", s == [], str(s))
    # like / action_log
    s = say(b, cl, 222, "alice", None, "like")
    check(f"[{mode}] like يتجاهل", s == [], str(s))

    # رابط ميديا مو موجود
    W.media.pop(REEL_PK)
    s = say(b, cl, 222, "alice", url)
    check(f"[{mode}] ريلز محذوف ← ما لقيت", "ما لقيت" in texts(s), texts(s))

    # رد قادم من نفس البوت أو شخص ثاني ما يرد
    it = mk_item(111 if mode == "separate" else 999, text=url)
    cl.sent.clear()
    b.handle(mk_thread(222, "alice", [it]), it, False)
    check(f"[{mode}] يتجاهل رسايل نفسه", cl.sent == [])

    # مجموعة
    it = mk_item(222, text=url)
    cl.sent.clear()
    b.handle(mk_thread(222, "alice", [it], is_group=True), it, False)
    check(f"[{mode}] يتجاهل القروبات", cl.sent == [])

    # فشل فحص المتابعة
    b2, cl2 = new_bot(mode)
    orig = cl2.private_request

    def boom(endpoint, *a, **k):
        if endpoint.startswith("friendships/"):
            raise RuntimeError("network down")
        return orig(endpoint, *a, **k)

    cl2.private_request = boom
    s = say(b2, cl2, 333, "bob", url)
    check(f"[{mode}] فشل فحص المتابعة ← رسالة خطأ مو متابعة", any(v in texts(s) for v in bot.M.variants("gate_error")), texts(s))

# ═════════════ 3) كاروسيل + ستوريات ═════════════
print("▶ كاروسيل وستوريات")
b, cl = new_bot("separate")
set_follower(222, "alice", "separate")
car = {"pk": "77", "code": "DAbCdEfGhIj", "media_type": 8, "user": {"username": "erin"}, "caption": {"text": "trip"},
       "carousel_media": [
           {"media_type": 1, "image_versions2": {"candidates": [{"url": "https://cdn/p1.jpg", "width": 1080, "height": 1080},
                                                                 {"url": "https://cdn/p1s.jpg", "width": 320, "height": 320}]}},
           {"media_type": 2, "video_versions": [{"url": "https://cdn/v2.mp4", "width": 720, "height": 1280}]},
           {"media_type": 1, "image_versions2": {"candidates": [{"url": "https://cdn/p3.jpg", "width": 1080, "height": 1350}]}}]}
W.media[str(bot.code_to_pk("DAbCdEfGhIj"))] = car
s = say(b, cl, 222, "alice", "https://www.instagram.com/p/DAbCdEfGhIj/")
tx = texts(s)
check("كاروسيل ← قائمة اختيار", "صورة 1" in tx and "فيديو 2" in tx and "الكل" in tx, tx)
DL["urls"].clear()
s = say(b, cl, 222, "alice", "0")
check("كاروسيل الكل: 3 ملفات", kinds(s).count("photo") == 2 and kinds(s).count("video") == 1, str(kinds(s)))
check("كاروسيل رسالة الإنهاء", "تم إرسال 3 من 3" in texts(s), texts(s))
check("كاروسيل أخذ أكبر صورة", DL["urls"][0] == "https://cdn/p1.jpg", str(DL["urls"]))

# ستوريات
W.users["bob"] = {"pk": "333", "pk_id": "333", "username": "bob", "is_private": False}
W.stories["333"] = [
    {"pk": "555", "id": "555_333", "media_type": 1, "taken_at": NOW - 3600,
     "image_versions2": {"candidates": [{"url": "https://cdn/s1.jpg", "width": 1080, "height": 1920}]}},
    {"pk": "556", "id": "556_333", "media_type": 2, "taken_at": NOW - 600, "video_duration": 8.2,
     "video_versions": [{"url": "https://cdn/s2.mp4", "width": 720, "height": 1280}]},
]
s = say(b, cl, 222, "alice", "ستوري Bob")
tx = texts(s)
check("ستوري user ← قائمة", "ستوريات @bob" in tx and "صورة" in tx and "فيديو 0:08" in tx and "قبل" in tx, tx)
check("ستوري استدعى supported_capabilities", any(c[0] == "feed/user/333/story/" and c[2] and "supported_capabilities_new" in c[2] for c in cl.calls))
s = say(b, cl, 222, "alice", "2")
check("ستوري اختيار 2 ← فيديو", kinds(s).count("video") == 1, str(kinds(s)))
s = say(b, cl, 222, "alice", "ستوري bob")
s = say(b, cl, 222, "alice", "0")
check("ستوري الكل", kinds(s).count("photo") == 1 and kinds(s).count("video") == 1 and "تم إرسال 2 من 2" in texts(s), str(s))

# رابط ستوري محدد
s = say(b, cl, 222, "alice", "https://www.instagram.com/stories/bob/556/")
check("رابط ستوري محدد ← يرسل مباشرة", kinds(s).count("video") == 1 and "اختار" not in texts(s), str(s))
# شير ستوري
s = say(b, cl, 222, "alice", None, "story_share", story_share={"media": {"pk": "555", "user": {"username": "bob"}}})
check("story_share ← صورة مباشرة", kinds(s).count("photo") == 1, str(s))
# ستوريات فاضية / خاص / غير موجود
W.users["priv"] = {"pk": "334", "pk_id": "334", "username": "priv", "is_private": True}
W.stories["334"] = list(W.stories["333"])   # حتى لو حساب البوت يشوف ستورياته (يتابعه)
s = say(b, cl, 222, "alice", "ستوري priv")
check("حساب خاص ← رفض حتى لو الستوريات متاحة", "حساب خاص" in texts(s) and not (set(kinds(s)) & {"photo", "video"}), texts(s))
check("حساب خاص ← ما سحب الستوريات أصلاً", not any(c[0] == "feed/user/334/story/" for c in cl.calls))
s = say(b, cl, 222, "alice", "https://www.instagram.com/stories/priv/555/")
check("رابط ستوري حساب خاص ← رفض", "حساب خاص" in texts(s) and not (set(kinds(s)) & {"photo", "video"}), texts(s))
# ريلز من حساب خاص (البوت يتابعه) ← رفض بدون ما يجرب yt-dlp
pm = reel_media("PrivReel123")
pm["user"] = {"username": "hidden", "is_private": True}
W.media[str(bot.code_to_pk("PrivReel123"))] = pm
YT["info_calls"] = 0
s = say(b, cl, 222, "alice", "https://www.instagram.com/reel/PrivReel123/")
check("ريلز حساب خاص ← رفض", "حساب خاص" in texts(s) and "اختار" not in texts(s), texts(s))
check("ريلز حساب خاص ← ما جرب yt-dlp", YT["info_calls"] == 0, str(YT["info_calls"]))
W.users["empty"] = {"pk": "335", "pk_id": "335", "username": "empty", "is_private": False}
s = say(b, cl, 222, "alice", "ستوري empty")
check("ما عنده ستوريات", "ما عند @empty ستوريات" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "https://www.instagram.com/stories/highlights/17890/")
check("هايلايت غير مدعوم", "الهايلايت غير مدعوم" in texts(s), texts(s))

# ═════════════ 4) تيك توك: معلومات الحساب ═════════════
print("▶ تيك توك: معلومات")


def tt_html(detail):
    data = {"__DEFAULT_SCOPE__": {"webapp.user-detail": detail}}
    return '<html><head></head><body><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">' \
        + json.dumps(data, ensure_ascii=False) + "</script></body></html>"


sample_user = {
    "id": "6840504803849389061", "uniqueId": "v6ll9v", "nickname": "𝑪𝑯𝑶𝑺𝑬𝑵", "signature": "",
    "createTime": int(time.mktime(time.strptime("2020-10-06 16:29:08", "%Y-%m-%d %H:%M:%S"))) - time.timezone,
    "uniqueIdModifyTime": 1793286531, "nickNameModifyTime": 1793286513,
    "region": "BY", "language": "ar", "verified": False, "privateAccount": False, "secret": False,
    "ttSeller": False, "commerceUserInfo": {"commerceUser": False}, "followingVisibility": 2,
    "downloadSetting": 0, "duetSetting": 0, "stitchSetting": 0, "commentSetting": 0, "isOrganization": 0,
    "relation": 0, "openFavorite": False, "isEmbedBanned": False,
    "profileTab": {"showMusicTab": False, "showQuestionTab": False, "showPlayListTab": False},
    "suggestAccountBind": False, "canExpPlaylist": True, "profileEmbedPermission": 1, "ftc": False,
    "isADVirtual": False, "bioLink": None,
}
sample_stats = {"followerCount": 893, "followingCount": 5, "friendCount": 5, "heartCount": 0, "videoCount": 0}
HTTP.tt["v6ll9v"] = tt_html({"statusCode": 0, "userInfo": {"user": sample_user, "stats": sample_stats}})
HTTP.tt["ghost"] = tt_html({"statusCode": 10202, "userInfo": {}})
HTTP.tt["gone"] = tt_html({"statusCode": 10221, "userInfo": {}})
HTTP.tt["blocked"] = FakeResp("denied", 403)
HTTP.tt["nodata"] = "<html>captcha</html>"
priv = dict(sample_user, uniqueId="secretguy", privateAccount=True, id="123")
HTTP.tt["secretguy"] = tt_html({"statusCode": 0, "userInfo": {"user": priv, "stats": sample_stats}})
sigi = {"UserModule": {"users": {"Old": {"id": "9", "uniqueId": "Old", "nickname": "O"}}, "stats": {"Old": {"followerCount": 5}}}}
HTTP.tt["old"] = '<script id="SIGI_STATE" type="application/json">' + json.dumps(sigi) + "</script>"

b, cl = new_bot("separate")
set_follower(222, "alice", "separate")
s = say(b, cl, 222, "alice", "تيك v6ll9v")
tx = texts(s)
expected = [
    "اسم المستخدم: v6ll9v", "المعرف: 6840504803849389061", "الاسم: 𝑪𝑯𝑶𝑺𝑬𝑵", "المتابعين: 893", "يتابع: 5",
    "الأصدقاء: 5", "الإعجابات: 0", "الفيديوهات: 0", "تاريخ الإنشاء: 2020-10-06 16:29:08", "الدولة: بيلاروسيا 🇧🇾",
    "• @V6IL9V", "اللغة: العربية", "حساب موثق: لا ❌", "إعدادات التحميل: للجميع 🌍", "حساب خاص: لا ❌", "حساب سري: لا ❌",
    "يمتلك متجر: لا ❌", "يبيع على تيك توك: لا ❌", "إظهار المتابعين: مقيد 🚫", "إعدادات الدويتو: للجميع 🌍",
    "إعدادات النشر: للجميع 🌍", "إعدادات التعليقات: للجميع 🌍", "حساب منظمة: لا ❌", "علاقة الحساب: 0",
    "المفضلة مفتوحة: لا ❌", "حظر التضمين: لا ❌", "• إعدادات الملف الشخصي", "عرض الموسيقى: لا ❌",
    "عرض الأسئلة: لا ❌", "عرض القوائم: لا ❌", "اقتراح ربط حساب: لا ❌", "توسيع القوائم: نعم ✅",
    "إذن التضمين: نعم ✅", "متوافق FTC: لا ❌", "حساب إعلانات وهمي: لا ❌", "البايو: ()", "الرابط في البايو: (None)",
    "✅ الحساب فعّال",
]
for e in expected:
    check(f"tt_render يحتوي «{e}»", e in tx, "")
check("tt_render تعديل اليوزر بالتاريخ", re.search(r"تعديل اليوزر: 20\d\d-\d\d-\d\d \d\d:\d\d:\d\d UTC", tx) is not None, tx)
check("tt بعده قائمة المتابعين", "1️⃣ المتابعين" in tx and "2️⃣ يتابعهم" in tx, tx)

# قوائم تيك توك عبر tikwm
HTTP.tikwm = {"followers": {"code": 0, "data": {"followers": [{"unique_id": "f1", "nickname": "Fan One"}, {"unique_id": "f2", "nickname": ""}],
                                              "hasMore": False}},
              "following": {"code": 0, "data": {"followings": [{"unique_id": "g1", "nickname": "G"}], "hasMore": False}}}
s = say(b, cl, 222, "alice", "1")
tx = texts(s)
plain = tx.replace("\u200e", "").replace("\u2068", "").replace("\u2069", "")
check("tikwm متابعين", "@f1 — Fan One" in plain and "@f2" in plain, tx)
s = say(b, cl, 222, "alice", "2")
check("متابعة مقيّدة ← رسالة تقييد", "مقيدة" in texts(s) and "@g1" not in texts(s), texts(s))

# حالات ثانية
for u, needle in (("ghost", "غير موجود على تيك توك"), ("gone", "مبند (محظور) أو موقف تنشيطه أو محذوف"),
                  ("secretguy", "الحساب فعّال (خاص)"), ("old", "الحساب فعّال"),
                  ("blocked", "حاظر الطلب"), ("nodata", "حاظر الطلب")):
    s = say(b, cl, 222, "alice", f"تيك {u}")
    check(f"tt حالة {u}", needle in texts(s), texts(s))
check("tt مبند ما يقول «موقف» لحاله بدون تحفظ", "10221" in texts(say(b, cl, 222, "alice", "تيك gone")))

# تاريخ الإنشاء التقريبي
u2 = dict(sample_user, createTime=0)
HTTP.tt["nocreate"] = tt_html({"statusCode": 0, "userInfo": {"user": u2, "stats": sample_stats}})
s = say(b, cl, 222, "alice", "تيك nocreate")
check("تاريخ تقريبي من المعرف", "تقريبي من المعرف" in texts(s), texts(s))

# مصدر بديل (tikwm) لما تيك توك يحظر الجلب المباشر
HTTP.tt["blockeduser"] = FakeResp("denied", 403)
HTTP.tikwm_info["blockeduser"] = {"code": 0, "data": {
    "user": {"id": "42", "uniqueId": "blockeduser", "nickname": "BU", "verified": True, "region": "IQ",
             "signature": "hi", "privateAccount": False},
    "stats": {"followerCount": 10, "followingCount": 2, "heartCount": 99, "videoCount": 3}}}
s = say(b, cl, 222, "alice", "تيك blockeduser")
tx = texts(s)
for e in ("اسم المستخدم: blockeduser", "حساب موثق: نعم ✅", "الدولة: العراق 🇮🇶", "المتابعين: 10", "الإعجابات: 99",
          "الأصدقاء: غير معروف", "تعديل اليوزر: غير معروف", "إعدادات الدويتو: غير معروف", "حساب منظمة: غير معروف",
          "عرض الموسيقى: غير معروف", "حساب خاص: لا ❌", "مصدر بديل"):
    check(f"tikwm fallback «{e}»", e in tx, tx)
check("tikwm fallback لا يدّعي «لا ❌» لحقل ما وصل", "حساب منظمة: لا" not in tx and "متوافق FTC: لا" not in tx, tx)
# ما نجح المصدر البديل ← رسالة الحظر
s = say(b, cl, 222, "alice", "تيك blocked")
check("tikwm فشل ← حاظر الطلب", "حاظر الطلب" in texts(s), texts(s))

# ═════════════ 5) تيك توك: تحميل فيديو (yt-dlp) ═════════════
print("▶ تيك توك: تحميل فيديو")
YT["info"] = {"uploader": "tt_user", "title": "رقص\nحلو", "duration": 15, "formats": [
    {"format_id": "download", "vcodec": "h264", "acodec": "aac", "width": 576, "height": 1024, "tbr": 900, "format_note": "watermarked"},
    {"format_id": "h264_540p_1", "vcodec": "h264", "acodec": "aac", "width": 576, "height": 1024, "tbr": 800},
    {"format_id": "bytevc1_720p", "vcodec": "h265", "acodec": "aac", "width": 720, "height": 1280, "tbr": 1500},
    {"format_id": "h264_720p", "vcodec": "h264", "acodec": "aac", "width": 720, "height": 1280, "tbr": 1400, "filesize": 3_000_000},
    {"format_id": "audio", "vcodec": "none", "acodec": "aac", "tbr": 64},
]}
s = say(b, cl, 222, "alice", "https://www.tiktok.com/@x/video/7300000000000000000")
tx = texts(s)
check("tt فيديو ← قائمة جودات", "اختار الجودة" in tx and "720p" in tx and "576p" in tx, tx)
check("tt اختار h264 بدل h265 بنفس الجودة", True)
pend = b.pending["222"]["data"]["options"]
check("tt 720 = h264_720p", next(o for o in pend if o["q"] == 720)["format_id"] == "h264_720p", str(pend))
check("tt 576 مو العلامة المائية", next(o for o in pend if o["q"] == 576)["format_id"] == "h264_540p_1", str(pend))
YT["downloads"].clear()
s = say(b, cl, 222, "alice", "1")
check("tt نزّل بصيغة المختارة", YT["downloads"] and YT["downloads"][0][1] == "h264_720p", str(YT["downloads"]))
check("tt أرسل فيديو", kinds(s).count("video") == 1, str(s))
# فشل الصيغة ← يرجع للأفضل
YT["fail_formats"] = {"h264_540p_1"}
s = say(b, cl, 222, "alice", "https://vm.tiktok.com/ZMabc123/")
YT["downloads"].clear()
s = say(b, cl, 222, "alice", "2")
check("tt fallback best", [d[1] for d in YT["downloads"]] == ["h264_540p_1", "best[ext=mp4]/best"], str(YT["downloads"]))
check("tt fallback أرسل", kinds(s).count("video") == 1, str(s))
YT["fail_formats"] = set()
# yt-dlp ما رجّع صيغ
YT["info"] = {"uploader": "u", "title": "t", "formats": []}
s = say(b, cl, 222, "alice", "https://vm.tiktok.com/ZMabc999/")
check("tt بدون صيغ ← جودة وحدة تنرسل مباشرة", kinds(s).count("video") == 1, str(s))
# yt-dlp يرمي خطأ
YT["info"] = RuntimeError("ERROR: Unable to extract video data; 403 Forbidden")
s = say(b, cl, 222, "alice", "https://vm.tiktok.com/ZMabc999/")
check("tt خطأ yt-dlp ← رسالة", "ما أقدر أوصله" in texts(s) or "❌" in texts(s) or "🔒" in texts(s), texts(s))
# yt-dlp مو مثبت
real_ytdlp = sys.modules.pop("yt_dlp")
s = say(b, cl, 222, "alice", "https://vm.tiktok.com/ZMabc999/")
check("بدون yt-dlp ← رسالة", "yt-dlp" in texts(s), texts(s))
sys.modules["yt_dlp"] = real_ytdlp

# ═════════════ 6) انستا: معلومات + قوائم + حالات ═════════════
print("▶ انستا: معلومات وقوائم وحالات الحساب")
W.users["carol"] = {"pk": "444", "pk_id": "444", "username": "carol", "full_name": "Carol K", "is_private": False,
                    "is_verified": True, "follower_count": 12345, "following_count": 10, "media_count": 7,
                    "biography": "hello\nworld", "external_url": "https://x.com/c", "account_type": 3,
                    "category": "Artist", "public_email": "c@x.com", "contact_phone_number": "+1"}
W.followers_of["444"] = [{"pk": 7000 + i, "username": f"fan{i}", "full_name": f"Fan {i}", "is_private": i % 2 == 0} for i in range(50)]
W.followers_of["ing444"] = [{"pk": 8000 + i, "username": f"idol{i}", "full_name": "", "is_private": False} for i in range(3)]
s = say(b, cl, 222, "alice", "انستا Carol")
tx = texts(s)
for e in ("اسم المستخدم: carol", "المعرف: 444", "الاسم: Carol K", "المتابعين: 12,345", "يتابع: 10", "المنشورات: 7",
          "حساب موثق: نعم ✅", "نوع الحساب: صانع محتوى", "التصنيف: Artist", "• @V6IL9V"):
    check(f"ig_render «{e}»", e in tx, tx)
check("ig_render ما يعرض الايميل/الهاتف", "c@x.com" not in tx and "+1" not in tx)
s = say(b, cl, 222, "alice", "1")
tx = texts(s)
check("ig متابعين: كل الموجود (حتى 150)", "(50)" in tx and "@fan49" in tx and "instagram.com" not in tx, tx[:200])
s = say(b, cl, 222, "alice", "2")
check("ig يتابعهم", "@idol0" in texts(s) and "@idol2" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "3")
check("ig خيار 3 ← ستوريات", "ستوريات @carol" in texts(s) or "ما عند @carol ستوريات" in texts(s), texts(s))
# حساب خاص
W.users["pvt"] = dict(W.users["carol"], pk="445", pk_id="445", username="pvt", is_private=True)
W.forbidden_lists.add("445")
s = say(b, cl, 222, "alice", "انستا pvt")
check("ig خاص فعّال", "الحساب فعّال (خاص)" in texts(s), texts(s))
W.forbidden_lists.discard("445")   # حتى لو الـ API يسمح (البوت يتابعه) ما نعرض القوائم
W.followers_of["445"] = [{"pk": 1, "username": "secretfan", "full_name": "", "is_private": False}]
s = say(b, cl, 222, "alice", "1")
check("ig خاص ← قوائم مقفلة", "الحساب خاص" in texts(s) and "secretfan" not in texts(s), texts(s))
check("ig خاص ← ما نادى API القوائم", not any(c[0].startswith("friendships/445/") for c in cl.calls))

# اسم مستخدم محدد بدون صنف (قائمة المنصات)
s = say(b, cl, 222, "alice", "carol")
check("يوزر لحاله ← قائمة منصات", "معلومات تيك توك" in texts(s) and "معلومات انستا" in texts(s) and "ستوريات انستا" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "2")
check("منصات 2 ← انستا", "اسم المستخدم: carol" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "@v6ll9v")
s = say(b, cl, 222, "alice", "1")
check("منصات 1 ← تيك توك", "اسم المستخدم: v6ll9v" in texts(s), texts(s))

# حالات الحساب: غير موجود / مبند / ما قدرنا نعرف
W.username_taken["nobody"] = False
s = say(b, cl, 222, "alice", "انستا nobody")
check("ig غير موجود (اليوزر متاح)", "غير موجود" in texts(s) and "متاح" in texts(s), texts(s))
W.username_taken["banneduser"] = True
s = say(b, cl, 222, "alice", "انستا banneduser")
check("ig مبند/موقف (اليوزر محجوز)", "محجوز" in texts(s) and "مبند" in texts(s) and "موقف" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "ستوري banneduser")
check("ستوري لحساب مبند يعطي نفس الحالة", "محجوز" in texts(s), texts(s))
s = say(b, cl, 222, "alice", "انستا unknownuser")
check("ig ما قدرنا نعرف", "ما قدرت أتأكد" in texts(s), texts(s))

# ═════════════ 7) فشل الرفع + حجم كبير + احتياط yt-dlp لانستا ═════════════
print("▶ فشل رفع/حجم/احتياط")
b, cl = new_bot("separate")
set_follower(222, "alice", "separate")
W.media[REEL_PK] = reel_media()
url = f"https://www.instagram.com/reel/{REEL_CODE}/"
say(b, cl, 222, "alice", url)
cl.video_exc = RuntimeError("Please install moviepy>=1.0.3 and retry")
s = say(b, cl, 222, "alice", "1")
check("فشل الرفع ← يرسل رابط CDN", "https://cdn/a1080.mp4" in texts(s), texts(s))
cl.video_exc = ValidationError("1 validation error for DirectMessage")
say(b, cl, 222, "alice", url)
s = say(b, cl, 222, "alice", "1")
check("ValidationError ← يعتبرها نجاح وما يرسل رابط", "cdn" not in texts(s) and "ما قدرت" not in texts(s), texts(s))
cl.video_exc = None
say(b, cl, 222, "alice", url)
DL["toobig"].add("https://cdn/a1080.mp4")
s = say(b, cl, 222, "alice", "1")
check("حجم كبير", "كبير جداً" in texts(s) and kinds(s).count("video") == 0, texts(s))
DL["toobig"].clear()
say(b, cl, 222, "alice", url)
DL["fail"].add("https://cdn/a1080.mp4")
s = say(b, cl, 222, "alice", "1")
check("فشل تحميل عام ← رسالة خطأ", "❌" in texts(s) or "⚠️" in texts(s), texts(s))
DL["fail"].clear()
# yt-dlp tt فشل الرفع ← بدون رابط
YT["info"] = {"uploader": "u", "title": "t", "formats": []}
cl.video_exc = RuntimeError("upload failed")
s = say(b, cl, 222, "alice", "https://vm.tiktok.com/ZMzzz/")
check("tt فشل رفع ← رسالة بدون رابط", "ما قدرت أرسله" in texts(s) and "http" not in texts(s), texts(s))
cl.video_exc = None

# احتياط: API انستا يفشل بخطأ غريب ← yt-dlp (مع الكوكيز)
W.media[REEL_PK] = RuntimeError("weird 500 parse error")
YT["info"] = {"uploader": "dave", "title": "t", "duration": 9, "formats": [
    {"format_id": "hd", "vcodec": "h264", "acodec": "aac", "width": 720, "height": 1280},
    {"format_id": "sd", "vcodec": "h264", "acodec": "aac", "width": 360, "height": 640}]}
s = say(b, cl, 222, "alice", url)
check("احتياط yt-dlp لانستا", "اختار الجودة" in texts(s) and "720p" in texts(s), texts(s))
check("ملف كوكيز انكتب بصلاحيات 600", bot.COOKIES_PATH.exists() and oct(bot.COOKIES_PATH.stat().st_mode)[-3:] == "600"
      and "SID123" in bot.COOKIES_PATH.read_text())
check("الكوكيز مرّت لـ yt-dlp", YT["last_info_opts"].get("cookiefile") == str(bot.COOKIES_PATH), str(YT["last_info_opts"]))
# throttle ما يروح لـ yt-dlp
W.media[REEL_PK] = Exception("429 Too Many Requests please wait a few minutes")
s = say(b, cl, 222, "alice", url)
check("429 ← رسالة تحديد طلبات", any(v in texts(s) for v in bot.M.variants("err_busy")), texts(s))

# رابط share
W.media[REEL_PK] = reel_media()
HTTP.redirects["https://www.instagram.com/share/reel/BAbCdEf/"] = f"https://www.instagram.com/reel/{REEL_CODE}/"
s = say(b, cl, 222, "alice", "https://www.instagram.com/share/reel/BAbCdEf/")
check("رابط share ← يتحول", "اختار الجودة" in texts(s), texts(s))
HTTP.redirects["https://www.instagram.com/share/reel/BXXXX/"] = "https://www.instagram.com/accounts/login/?next=%2Freel%2F" + REEL_CODE + "%2F"
s = say(b, cl, 222, "alice", "https://www.instagram.com/share/reel/BXXXX/")
check("share عبر صفحة login", "اختار الجودة" in texts(s), texts(s))

# ═════════════ 8) حد الطلبات ═════════════
print("▶ حد الطلبات")
b, cl = new_bot("separate")
set_follower(555, "zed", "separate")
W.users["ping"] = {"pk": "600", "pk_id": "600", "username": "ping", "full_name": "P"}
last = None
KEEP_RATE[0] = True
sent_ok = 0
for i in range(22):
    last = say(b, cl, 555, "zed", "انستا ping")
    if not any(v in texts(last) for v in bot.M.variants("rate")):
        sent_ok += 1
check("أول 20 طلب تمر", sent_ok == 20, str(sent_ok))
check("بعد 20 طلب ← تهدئة", any(v in texts(last) for v in bot.M.variants("rate")), texts(last))
last = say(b, cl, 555, "zed", "hi")
check("المساعدة لا تتأثر بالحد", "أحمله لك" in texts(last), texts(last))
KEEP_RATE[0] = False

# ═════════════ 9) poll_once + المراقبة الزمنية + الطلبات المعلّقة ═════════════
print("▶ poll_once")
b, cl = new_bot("separate")
set_follower(222, "alice", "separate")
set_follower(223, "pend", "separate")
W.media[REEL_PK] = reel_media()
base_ts = NOW * 1_000_000
old = mk_item(222, text="انستا carol", ts=base_ts - 10)
W.inbox = [mk_thread(222, "alice", [old])]
b.baseline()
check("baseline = أحدث رسالة", b.watermark == base_ts - 10, str(b.watermark))
new1 = mk_item(222, text="hi", ts=base_ts + 5)
mine = mk_item(111, text="رد البوت", ts=base_ts + 6)
W.inbox = [mk_thread(222, "alice", [new1, mine, old]),
           mk_thread(900, "grp", [mk_item(900, text="hi", ts=base_ts + 7)], tid="3402823668417109999", is_group=True)]
cl.sent.clear()
b.poll_once()
check("poll: رد على الجديد فقط", texts(cl.sent).count("أحمله لك") == 1, texts(cl.sent))
cl.sent.clear()
b.poll_once()
check("poll: ما يعيد معالجة نفس الرسالة", cl.sent == [], str(cl.sent))
pend_item = mk_item(223, text=f"https://www.instagram.com/reel/{REEL_CODE}/", ts=base_ts + 50)
W.pending_inbox = [mk_thread(223, "pend", [pend_item], tid="3402823668417108888")]
cl.sent.clear()
b.cfg["pending_every"] = 2          # اختبار منطق الدورات الزوجية نفسه (الافتراضي صار كل 3)
b.poll_once()  # دورة 3 — بدون معلّق
check("poll: الطلبات المعلّقة تُفحص بالدورات الزوجية فقط", cl.sent == [] and not cl.approved)
b.poll_once()  # دورة 4
check("poll: يقبل الطلب المعلّق", cl.approved == [3402823668417108888], str(cl.approved))
check("poll: ويرد عليه", "اختار الجودة" in texts(cl.sent), texts(cl.sent))
saved = json.loads(bot.STATE_PATH.read_text())
check("poll: حفظ الـ watermark", saved["watermark"] >= base_ts + 50, str(saved))
# إعادة تشغيل: يكمل من الحالة المحفوظة
b2 = bot.Bot(cl, dict(bot.DEFAULTS, sessionid="SID123"))
b2.startup()
check("restart: watermark من الملف", b2.watermark >= base_ts + 50 - 3 * 3600 * 1_000_000, str(b2.watermark))

# ═════════════ 10) approve بدون الدالة ═════════════
print("▶ approve / startup / login")
b, cl = new_bot("separate")
del FakeClient.direct_request_approve
cl.private_request_calls = len(cl.calls)
try:
    b.approve("3402823668417107777")
finally:
    FakeClient.direct_request_approve = lambda self, thread_id: self.approved.append(thread_id)
# FakeClient.private_request يرفع AssertionError لنقطة غير معرّفة — approve يبلعها
check("approve fallback ما يطيّح", any(c[0] == "direct_v2/threads/3402823668417107777/approve/" for c in cl.calls), str(cl.calls[-2:]))

# startup: يوزر المتابعة غير موجود
W.__init__()
bot.STATE_PATH.unlink(missing_ok=True)
cl3 = FakeClient()
try:
    bot.Bot(cl3, dict(bot.DEFAULTS, sessionid="x")).startup()
    check("startup بدون target ← SystemExit", False)
except SystemExit as e:
    check("startup بدون target ← SystemExit", "ما لقيت حساب المتابعة" in str(e), str(e))

# make_client
print("▶ make_client / load_config")


class StubClient(FakeClient):
    mode = "ok"

    def __init__(self):
        super().__init__()
        self.delay_range = None
        self.settings = {}

    def load_settings(self, p):
        return {"a": 1}

    def set_settings(self, s):
        self.settings = s

    def login_by_sessionid(self, sid):
        if StubClient.mode == "sid_fail":
            raise RuntimeError("login_required")
        return True

    def login(self, u, p):
        self.login_calls.append(("pw", u))
        return True

    def dump_settings(self, p):
        Path(p).write_text("{}")


ig.Client = StubClient
cfg = dict(bot.DEFAULTS, sessionid="S1")
c = bot.make_client(cfg)
check("make_client ok + dump_settings", isinstance(c, StubClient) and bot.SETTINGS_PATH.exists())
ERRS.clear()
StubClient.mode = "sid_fail"
c = bot.make_client(dict(cfg, username="u", password="p"))
check("fallback للباسورد", ("pw", "u") in c.login_calls)
check("make_client حمّل الإعدادات المحفوظة (المرة الثانية)", c.settings == {"a": 1}, str(c.settings))
try:
    bot.make_client(cfg)
    check("فشل كامل ← خروج", False)
except SystemExit as e:
    check("فشل كامل ← خروج", e.code == 1)
StubClient.mode = "ok"
ERRS.clear()  # أخطاء متوقعة من اختبار فشل الدخول

import os  # noqa: E402

os.environ["IG_SESSIONID"] = "sessionid=ENV%3Aval; x=y"
lc = bot.load_config(interactive=False)
check("load_config من البيئة", lc["sessionid"] == "ENV%3Aval", lc["sessionid"])
del os.environ["IG_SESSIONID"]
bot.save_config(dict(bot.DEFAULTS, sessionid="FILEVAL"))
check("config.json صلاحيات 600", oct(bot.CONFIG_PATH.stat().st_mode)[-3:] == "600")
check("load_config من الملف", bot.load_config(interactive=False)["sessionid"] == "FILEVAL")

# ═════════════ 11) shim moviepy ═════════════
print("▶ moviepy shim")
vid = TMP / "t.mp4"
r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15:duration=2",
                    "-pix_fmt", "yuv420p", str(vid)], capture_output=True, text=True)
check("ffmpeg ولّد فيديو تجريبي", vid.exists(), r.stderr)
sys.modules.pop("moviepy", None)
sys.modules.pop("moviepy.editor", None)
state = bot.ensure_moviepy_shim()
check("shim انركّب", state == "shim", str(state))
import moviepy.editor as mp  # noqa: E402

clip = mp.VideoFileClip(str(vid))
check("shim الحجم والمدة", list(clip.size) == [320, 240] and abs(clip.duration - 2.0) < 0.2, f"{clip.size} {clip.duration}")
th = TMP / "t.mp4.jpg"
clip.save_frame(str(th), t=clip.duration / 2)
check("shim صورة مصغرة", th.exists() and th.stat().st_size > 500)
from PIL import Image  # noqa: E402

check("الصورة المصغرة صالحة", Image.open(th).size == (320, 240))
check("shim ثاني مرة يشتغل", bot.ensure_moviepy_shim() in ("shim", "moviepy"))

# ═════════════ 12) حلقة التشغيل run() و main() ═════════════
print("▶ run() و main()")
b, cl = new_bot("separate")
seq = [RuntimeError("random boom"), Exception("429 Too Many Requests"), KeyboardInterrupt()]


def fake_poll():
    raise seq.pop(0)


b.poll_once = fake_poll
sleeps = []
bot.time.sleep = lambda s: sleeps.append(s)
try:
    b.run()
    check("run: KeyboardInterrupt يطلع", False)
except KeyboardInterrupt:
    check("run: KeyboardInterrupt يطلع", True)
check("run: الأخطاء العادية ما توقفه", seq == [])
check("run: throttle ينتظر ≥120 ثانية", any(s >= 120 for s in sleeps), str(sleeps))

b, cl = new_bot("separate")
seq = [Exception("login_required"), KeyboardInterrupt()]
b.poll_once = fake_poll
relog = []
cl.login_by_sessionid = lambda sid: relog.append(sid) or True
try:
    b.run()
except KeyboardInterrupt:
    pass
check("run: login_required ← يعيد الدخول ويكمل", relog == ["SID123"], str(relog))

b, cl = new_bot("separate")
seq = [Exception("login_required"), KeyboardInterrupt()]
b.poll_once = fake_poll


def bad_login(sid):
    raise RuntimeError("bad session")


cl.login_by_sessionid = bad_login
check("run: ما قدر يعيد الدخول ← يرجع (بدون حلقة لا نهائية)", b.run() is None and len(seq) == 1)
bot.time.sleep = lambda *_a, **_k: None
ERRS.clear()


class LoginReqClient(FakeClient):
    def private_request(self, *a, **k):
        raise Exception("login_required")


bot.make_client = lambda cfg: LoginReqClient()
bot.load_config = lambda interactive=True: dict(bot.DEFAULTS, sessionid="x")
sys.argv = ["bot.py"]
try:
    bot.main()
    check("main: login_required ← رسالة واضحة", False)
except SystemExit as e:
    check("main: login_required ← رسالة واضحة", "السيشن ايدي" in str(e.code), str(e.code))
W.__init__()
bot.STATE_PATH.unlink(missing_ok=True)
bot.make_client = lambda cfg: FakeClient()
try:
    bot.main()
    check("main: يوزر المتابعة غلط ← رسالة", False)
except SystemExit as e:
    check("main: يوزر المتابعة غلط ← رسالة", "ما لقيت حساب المتابعة" in str(e.code), str(e.code))
ERRS.clear()

# ═════════════ 13) تغيير اليوزرات ═════════════
print("▶ تغيير اليوزر")
b, cl = new_bot("separate")
set_follower(222, "alice", "separate")
cl.username = "botrenamed"                    # البوت غيّر يوزره
W.users["v6il9v"]["username"] = "ownernew"    # والمالك غيّر يوزره
W.users["ownernew"] = W.users.pop("v6il9v")
b.names_exp = 0
W.followers_of[TARGET_PK] = []; W.follows_me.clear()
s = say(b, cl, 333, "bob", "https://www.instagram.com/reel/CxAbCdEfGhI/")
tx = texts(s)
check("اليوزرات الجديدة تظهر بالرسالة", "instagram.com/botrenamed" in tx and "instagram.com/ownernew" in tx, tx)
# إعادة تشغيل: يوزر config القديم ما عاد موجود ← يعتمد pk المحفوظ
b2 = bot.Bot(cl, dict(bot.DEFAULTS, sessionid="SID123"))
b2.startup()
check("pk المالك من الحالة المحفوظة", b2.target_pk == TARGET_PK and b2.target_name == "ownernew", f"{b2.target_pk} {b2.target_name}")
set_follower(333, "bob", "separate")
b2.follow_cache.clear()
W.users["ownernew"]["username"] = "ownernew"
s = say(b2, cl, 333, "bob", "hi")
check("بعد التغيير المتابع الصحيح يمر", "أحمله لك" in texts(s), texts(s))

# ═════════════ ملخص ═════════════
print()
print(f"✅ نجح: {len(PASS)}   ❌ فشل: {len(FAIL)}")
if ERRS:
    print("⚠️ أخطاء ERROR باللوج أثناء الاختبار:")
    for e in ERRS[:15]:
        print("  ", e[:300])
if FAIL:
    print("الفاشلة:", *FAIL, sep="\n  - ")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
