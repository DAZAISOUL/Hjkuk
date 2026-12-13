# -*- coding: utf-8 -*-
"""خطوط مزخرفة/رموز (بدون مستطيلات)، بطاقات إضافية + حقوق، تمييز المتكلمين بالذكاء."""
import io
import os
import sqlite3
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cards  # noqa: E402
import test_follow_cards as tf  # noqa: E402
from economy import Economy  # noqa: E402
from group_service import GroupService  # noqa: E402
from PIL import Image  # noqa: E402
from points_ui import PointsUI  # noqa: E402
from test_group_service import Inline  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


class CleanTests(unittest.TestCase):
    def test_fancy_fonts_become_plain(self):
        ok(cards.clean("𝓐𝓶𝓻 𝕭𝖔𝖙 ａｂｃ Ⓐ ℌ") == "Amr Bot abc A H", cards.clean("𝓐𝓶𝓻 𝕭𝖔𝖙 ａｂｃ Ⓐ ℌ"))
        ok(cards.clean("ﷲ") == "الله")
        ok(cards.clean("أحمد  الجبوري") == "أحمد الجبوري", "العربي ما ينلمس")
        ok(cards.clean("مُحَمَّد") == "مُحَمَّد", "التشكيل يبقى")

    def test_unsupported_glyphs_dropped_not_boxes(self):
        cm = cards._cmap()
        ok(cm is not None, "fontTools موجود")
        out = cards.clean("a𓆩b🫠c‍⁠d")
        ok(out == "abcd", repr(out))
        ok(all(ord(c) in cm or c == " " for c in cards.clean("𝓗𝓲 ꧁༺ 𓆩 ✿ ♥ ☆ ★")))

    def test_names_fully_decorative_fall_back(self):
        jpg = cards.profile_card({"username": "zed", "full_name": "𓆩𓆪", "follower_count": 1}, "@b")
        ok(jpg[:2] == b"\xff\xd8")


class CardTests(unittest.TestCase):
    def test_stat_card_and_copyright(self):
        a = cards.stat_card("رصيدك", "@u", [("10", "نقطة", True), ("ذهبي", "الرتبة")],
                            [{"text": "مهمة", "value": "1/5", "progress": .2}, "صف"], avatar=tf.face(), brand="@bot")
        b = cards.stat_card("رصيدك", "@u", [("10", "نقطة", True), ("ذهبي", "الرتبة")],
                            [{"text": "مهمة", "value": "1/5", "progress": .2}, "صف"], avatar=tf.face(), brand="")
        im = Image.open(io.BytesIO(a))
        ok(im.size[0] == 1080 and 500 < im.size[1] < 1500, im.size)
        ok(a != b, "الحقوق/العلامة تظهر لما فيه براند")
        ok(not tf.gray_only(a), "صورة المستخدم ظاهرة")
        ok(tf.gray_only(cards.stat_card("x", "", [("1", "a")], ["r"], brand="@b", initial="x")), "أسود/أبيض")

    def test_empty_stat_card(self):
        ok(cards.stat_card("فاضي", "", (), (), empty="لا شي")[:2] == b"\xff\xd8")


class SpecTests(unittest.TestCase):
    def setUp(self):
        self.eco = Economy(sqlite3.connect(":memory:", check_same_thread=False), cfg={"ctl": {"band": 1e9}})
        self.ui = PointsUI(self.eco, brand="@b")

    def test_specs(self):
        for cmd, kind in (("نقاطي", "stat"), ("رتب", "stat"), ("مهام", "stat")):
            out, spec = self.ui.handle_ex("501", "ali", cmd, "dm")
            ok(out and spec and spec["kind"] == kind and spec["title"], (cmd, spec))
            cards.stat_card(spec["title"], "", spec.get("stats", ()), spec.get("rows", ()), brand="@b")
        self.eco.admin_grant("501", 5)
        self.eco._mint("501", "chat", 30, ref="t1")
        out, spec = self.ui.handle_ex("501", "ali", "توب", "dm")
        ok(spec and spec["kind"] == "list" and spec["rows"][0]["pk"] == "501", spec)
        cards.list_card(spec["title"], spec["subtitle"], [{k: v for k, v in r.items() if k != "pk"} for r in spec["rows"]])
        out, spec = self.ui.handle_ex("501", "ali", "كلام عادي", "dm")
        ok(out is None and spec is None)
        ok(self.ui.handle("501", "ali", "نقاطي", "dm") and True)


class GroupTests(tf.Base):
    def setUp(self):
        super().setUp()
        self.eco = Economy(self.db, cfg={"ctl": {"band": 1e9}})
        self.sent = []
        self.host.send_spec_card = lambda tid, spec, uid="", uname="": self.sent.append((tid, spec, uid, uname))
        self.svc.eco, self.svc.points_ui = self.eco, PointsUI(self.eco, brand="@b")

    def test_points_card_then_text(self):
        self.say("اوليفر نقاطي", uid="201")
        ok(len(self.sent) == 1 and self.sent[0][1]["title"] == "مستواك" and self.sent[0][2] == "201", self.sent)
        ok(any("مستواك" in t for t in self.cl.texts("G1")), self.cl.texts("G1"))

    def test_card_failure_keeps_text(self):
        def boom(*a, **k):
            raise ValueError("x")
        self.host.send_spec_card = boom
        self.say("اوليفر نقاطي", uid="202")
        ok(any("مستواك" in t for t in self.cl.texts("G1")), self.cl.texts("G1"))

    def test_speaker_block_separates_people(self):
        self.say("انا احب الشاي", uid="201")
        self.say("وانا اكره الشاي", uid="202")
        t1, t2 = self.svc._tag("201"), self.svc._tag("202")
        ok(t1 != t2 and t1.startswith("#") and len(t1) == 4, (t1, t2))
        sysmsg = self.svc._build_system("G1", "منو يحب الشاي", "202", "user2", self.svc._who("201", "user1"))
        ok(f"السائل الحالي (اللي تجاوبه هسة): {t2} @user2" in sysmsg, sysmsg[-700:])
        ok("وهو شخص مختلف عن السائل" in sysmsg and f"{t1} @user1" in sysmsg, sysmsg[-700:])
        ok("لا تنسب كلام" in sysmsg and f"آخر رسائل {t2} @user2 (Name 2) نفسه" in sysmsg, sysmsg[-700:])
        mine = sysmsg.split("نفسه (حتى")[1]
        ok("وانا اكره الشاي" in mine and "انا احب الشاي" not in mine, mine)
        ok("أعضاء ثانيين" in sysmsg and t1 in sysmsg.split("أعضاء ثانيين")[1], "roster")

    def test_lookalike_usernames_get_distinct_identity(self):
        svc = self.svc
        svc.names.update({"301": "i6ll9ll", "302": "v6il9v", "303": "i6l19ll"})
        svc.fullnames.update({"301": "M", "302": "𝓥𝓲𝓵 😀 فيل", "303": "M"})
        tags = {svc._tag(u) for u in ("301", "302", "303")}
        ok(len(tags) == 3, tags)
        ok("(Vil فيل)" in svc._who("302", "v6il9v") or "(" in svc._who("302", "v6il9v"), svc._who("302", "v6il9v"))
        ok("(M)" in svc._who("301", "i6ll9ll"))

    def test_ai_jobs_parallel_per_user_and_profile_nonblocking(self):
        keys = []
        class Ex:
            def submit(self, key, fn, *a, **k):
                keys.append(key)
        self.svc.ai = type("A", (), {"available": lambda s: True, "ask": lambda s, *a, **k: "x"})()
        self.host.heavy = Ex()
        self.svc.eco = None
        self.say("اوليفر شنو اخبارك اليوم", uid="201")
        self.T[0] += 30
        self.say("اوليفر وانت شلونك بعد", uid="202")
        ok(keys == ["g:G1:201", "g:G1:202"], keys)
        called = []
        self.cl.user_info = lambda pk: called.append(pk) or type("I", (), {"username": "u", "full_name": "n"})()
        r = self.svc._profile_cached("203")
        ok(r == {}, "أول مرة: ما ننتظر")
        for _ in range(100):
            if called and "203" not in self.svc._profile_warming:
                break
            import time; time.sleep(0.01)
        ok(called == [203] and self.svc._profile_cached("203").get("full_name") == "n", called)

    def test_tone_guard_in_system_prompt(self):
        from igcommon import TONE_GUARD
        sysmsg = self.svc._build_system("G1", "هلا", "201", "user1", None)
        ok(TONE_GUARD in sysmsg and "بدون شتائم" in sysmsg, "ضابط النبرة موجود")
        self.svc.cfg["tone_guard"] = False
        ok(TONE_GUARD not in self.svc._build_system("G1", "هلا", "201", "user1", None))
        from group_service import DEFAULT_PERSONA
        ok("شتايم" not in DEFAULT_PERSONA.replace("بدون شتائم", "") and "ممازح" not in DEFAULT_PERSONA)

    def test_engagement_spec(self):
        self.say("هلا", uid="201")
        spec = self.svc._engagement_spec("G1")
        ok(spec is None or spec["kind"] == "stat")


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=0).result
    print(f"{CHECKS[0]} checks passed" if r.wasSuccessful() else "FAILED")
    sys.exit(0 if r.wasSuccessful() else 1)
