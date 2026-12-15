# -*- coding: utf-8 -*-
"""بطاقات الصور (أبيض/أسود + صور المستخدمين) وأوامر المتابعة + القبول التلقائي."""
import io
import os
import sqlite3
import sys
import threading
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cards  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from test_group_service import FakeClient, FakeHost, GroupService, Inline  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def face(color=(200, 60, 60)):
    im = Image.new("RGB", (320, 320), color)
    ImageDraw.Draw(im).ellipse((90, 40, 230, 180), fill=(250, 250, 250))
    b = io.BytesIO()
    im.save(b, "JPEG")
    return b.getvalue()


def gray_only(jpeg):
    im = Image.open(io.BytesIO(jpeg)).convert("RGB").resize((108, 100))
    data = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
    return all(max(p) - min(p) <= 6 for p in data)


class CardTests(unittest.TestCase):
    USER = {"username": "v6il9v", "full_name": "أحمد الجبوري", "biography": "مطوّر " * 40, "follower_count": 12873,
            "following_count": 431, "media_count": 98, "is_verified": True, "is_private": True}

    def test_profile_card_shape_theme_and_avatar(self):
        plain = cards.profile_card(self.USER, "@bot")
        im = Image.open(io.BytesIO(plain))
        ok(plain[:2] == b"\xff\xd8" and im.size[0] == 1080 and 500 < im.size[1] < 1400, im.size)
        ok(gray_only(plain), "بدون صورة: الثيم أبيض/أسود فقط")
        with_av = cards.profile_card(self.USER, "@bot", avatar=face())
        im2 = Image.open(io.BytesIO(with_av)).convert("RGB")
        ok(not gray_only(with_av), "صورة المستخدم ظاهرة (ملوّنة)")
        px = im2.getpixel((1080 - 48 - 10 - 200 + 34, 84 + 100))
        ok(px[0] > px[2] + 40, f"لون الصورة بمنطقة الأفتار {px}")

    def test_list_card_rows_with_avatars_and_empty(self):
        rows = [{"text": f"@user{i}", "sub": "اسم", "avatar": face() if i % 2 else None} for i in range(20)]
        data = cards.list_card("عنوان", "فرعي", rows, stats=[(20, "عدد", True), (40, "كل")], brand="@b", page=1, pages=2)
        im = Image.open(io.BytesIO(data))
        ok(im.size[0] == 1080 and im.size[1] < 1500, im.size)
        ok(len(cards.list_card("فاضي", "", [], brand="@b")) > 1000, "قائمة فاضية تنرسم")
        ok(gray_only(cards.list_card("t", "s", [{"text": "@a"}, "@b", ("@c", "x")], brand="@b")), "صفوف بدون صور رمادية")

    def test_fallback_shaping_without_raqm(self):
        calls = []
        ar = types.ModuleType("arabic_reshaper"); ar.reshape = lambda t: calls.append(t) or t
        bd = types.ModuleType("bidi"); alg = types.ModuleType("bidi.algorithm"); alg.get_display = lambda t: t[::-1]
        bd.algorithm = alg
        old = (cards.RAQM, sys.modules.get("arabic_reshaper"), sys.modules.get("bidi"), sys.modules.get("bidi.algorithm"))
        cards.RAQM = False
        sys.modules.update({"arabic_reshaper": ar, "bidi": bd, "bidi.algorithm": alg})
        try:
            data = cards.profile_card(self.USER, "@bot")
            ok(data[:2] == b"\xff\xd8" and calls, "المسار البديل يشتغل ويستدعي التشكيل")
        finally:
            cards.RAQM = old[0]
            for k, v in zip(("arabic_reshaper", "bidi", "bidi.algorithm"), old[1:]):
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_abbr(self):
        ok([cards.abbr(x) for x in (5, 1234, 12873, 2_500_000, None)] == ["5", "1,234", "12.9K", "2.5M", "—"])


class Base(unittest.TestCase):
    def setUp(self):
        self.T = [1_700_000_000.0]
        self.cl = FakeClient()
        self.host = FakeHost(self.cl, Inline())
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.users = [{"pk": str(200 + i), "username": f"user{i}", "full_name": f"Name {i}",
                       "profile_pic_url": f"http://cdn/{i}.jpg"} for i in range(1, 7)]
        self.cl.members["G1"] = self.users
        self.images, self.host.brand, self.host.owner_username = [], "@bot", "boss"
        self.host.send_image = lambda tid, data: self.images.append((tid, data))
        self.followers = [{"pk": "201", "username": "user1"}, {"pk": "203", "username": "user3"}]
        self.host.follow_list = lambda kind: self.followers if kind == "followers" else [{"pk": "205", "username": "user5"}]
        self.host.owner_info = lambda: {"follower_count": 2, "following_count": 1}
        cards.fetch_images = lambda urls, **k: {u: face() for u in urls if u}
        self.svc = GroupService(self.host, {"env": {}, "persona_path": "/x", "reply_delay": 0}, self.db,
                                threading.RLock(), clock=lambda: self.T[0])
        self.svc.sleep = lambda s: None
        self.svc.startup()

    def say(self, text, uid="900"):
        item = {"item_id": f"c{len(self.cl.sent)}{text}", "user_id": uid, "item_type": "text", "text": text,
                "timestamp": int(self.T[0] * 1e6)}
        th = {"thread_id": "G1", "is_group": True, "users": self.users, "admin_user_ids": ["100"],
              "items": [item], "thread_title": "الشلة"}
        self.T[0] += 1
        self.svc.process_threads([th])


class FollowCmdTests(Base):
    def test_nonfollowers_image_plus_summary(self):
        self.say(".غير متابعين")
        ok(len(self.images) == 1 and self.images[0][0] == "G1" and self.images[0][1][:2] == b"\xff\xd8")
        txt = self.cl.texts("G1")
        ok(len(txt) == 1 and "4 من 6" in txt[0] and "@boss" in txt[0], txt)

    def test_aliases_page_and_admin_only(self):
        self.say("مين ما يتابعني".join([".", ""]))
        ok(len(self.images) == 1, "alias")
        self.say(".الغير متابعيني")
        ok(len(self.images) == 2, "alias الغير متابعيني")
        self.images.clear(); self.cl.sent.clear()
        self.say(".غير متابعين", uid="201")
        ok(len(self.images) == 0, "غير الأدمن يتجاهل")
        self.svc.cfg["follow_page_size"] = 2
        self.say(".غير متابعين 2")
        ok(len(self.images) == 1 and any("4 من 6" in t for t in self.cl.texts("G1")))

    def test_removed_commands_point_to_remaining(self):
        self.say(".متابعيني")
        self.say(".اتابع")
        ok(len(self.images) == 0, "ما ترسم قوائم فردية")
        t = self.cl.texts("G1")
        ok(len(t) == 2 and ".ما يتابعوني" in t[0] and ".غير متابعين" in t[0], t)

    def test_incomplete_followers_verified_not_false_positive(self):
        """قائمة المتابعين ناقصة (انستا قطعها) ← ما يظهر اللي يتابعك فعلاً."""
        self.followers = [{"pk": "201", "username": "user1"}]          # القائمة ناقصة: user3 يتابعه فعلاً
        self.host.owner_info = lambda: {"follower_count": 2, "following_count": 1}
        really = {"201", "203"}
        self.host.follows_owner = lambda pk, un: pk in really
        self.say(".غير متابعين")
        t = "\n".join(self.cl.texts("G1"))
        ok("4 من 6" in t and "فحص مباشر" in t and "استبعدت 1" in t, t)
        ok("instagram.com/user3" not in t and "instagram.com/user2" in t, t)

    def test_text_fallback_when_card_fails(self):
        del self.host.send_image
        self.say(".غير متابعين")
        out = self.cl.texts("G1")
        ok(len(out) == 1 and "@user2" in out[0] and "@user1" not in out[0] and "4 من 6" in out[0], out)

    def test_empty_followers_warns(self):
        self.followers = []
        self.say(".غير متابعين")
        ok(self.images == [] and any("فاضية" in t for t in self.cl.texts("G1")))

    def test_failure_reports(self):
        def boom(kind):
            raise RuntimeError("x")
        self.host.follow_list = boom
        self.say(".غير متابعين")
        ok(any("تعذّر" in t for t in self.cl.texts("G1")))


class FollowRobustnessTests(Base):
    def test_non_admin_gets_refusal(self):
        self.say(".غير متابعين", uid="201")
        ok(self.images == [] and any("للأدمن" in t for t in self.cl.texts("G1")), self.cl.texts("G1"))

    def test_unexpected_error_still_replies(self):
        self.host.send_image = lambda tid, data: (_ for _ in ()).throw(RuntimeError("x"))
        cards.list_card = lambda *a, **k: (_ for _ in ()).throw(ValueError("render"))
        try:
            self.say(".غير متابعين")
        finally:
            import importlib
            importlib.reload(cards)
        ok(any("@user2" in t for t in self.cl.texts("G1")), self.cl.texts("G1"))


class ConfigEnvTests(unittest.TestCase):
    def test_env_overrides(self):
        for m in ("instagrapi", "instagrapi.config", "yt_dlp"):
            sys.modules.setdefault(m, types.ModuleType(m))
        import dm_core
        keys = ("FOLLOW_USERNAME", "BRAND", "BOT_MODE", "CONFIG_JSON", "IG_SESSIONID")
        old = {k: os.environ.get(k) for k in keys}
        old_path = dm_core.CONFIG_PATH
        dm_core.CONFIG_PATH = dm_core.Path("/nonexistent/config.json")
        try:
            os.environ.update({"FOLLOW_USERNAME": "@my_personal", "BRAND": "@brand", "IG_SESSIONID": "abc",
                               "CONFIG_JSON": '{"poll_fast_seconds": 1.2, "follow_username": "ignored"}'})
            cfg = dm_core.load_config(interactive=False)
            ok(cfg["follow_username"] == "@my_personal" and cfg["brand"] == "@brand" and cfg["poll_fast_seconds"] == 1.2, cfg)
        finally:
            dm_core.CONFIG_PATH = old_path
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


class AutoAcceptTests(Base):
    def test_follower_requests_auto_accepted_others_voted(self):
        self.host.follows_owner = lambda uid, uname: uid == "300"
        self.cl.requests["G1"] = {"300": "fan", "301": "stranger"}
        th = {"thread_id": "G1", "is_group": True, "users": self.users, "admin_user_ids": ["100"], "items": [],
              "thread_title": "الشلة"}
        self.svc.process_threads([th])
        self.svc.tick()
        ok(("approve", "G1", ["300"]) in [(a, t, [str(x) for x in u] if isinstance(u, (list, tuple)) else u)
                                           for a, t, u in self.cl.actions] or any(a[0] == "approve" for a in self.cl.actions),
           self.cl.actions)
        ok("G1_300" not in self.svc.polls and "G1_301" in self.svc.polls, list(self.svc.polls))

    def test_disabled(self):
        self.svc.cfg["auto_accept_followers"] = False
        self.host.follows_owner = lambda uid, uname: True
        self.cl.requests["G1"] = {"300": "fan"}
        th = {"thread_id": "G1", "is_group": True, "users": self.users, "admin_user_ids": ["100"], "items": [],
              "thread_title": "الشلة"}
        self.svc.process_threads([th])
        self.svc.tick()
        ok("G1_300" in self.svc.polls and not self.cl.actions)


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=0).result
    print(f"{CHECKS[0]} checks passed" if r.wasSuccessful() else "FAILED")
    sys.exit(0 if r.wasSuccessful() else 1)
