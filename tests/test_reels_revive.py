# -*- coding: utf-8 -*-
"""التعليق على الريلز + فتح سالفة لما الكروب يسكت."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
import vision  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


class AI:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def available(self):
        return True

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400, **kw):
        self.calls.append((prompt, system, kw))
        return self.answers.pop(0) if self.answers else "SKIP"


def reel(iid, uid="202", off=0, caption="قطة تسقط من الطاولة"):
    return {"item_id": iid, "user_id": uid, "item_type": "clip", "timestamp": 0,
            "clip": {"clip": {"code": "ABC123", "caption": {"text": caption}, "user": {"username": "catpage"},
                              "image_versions2": {"candidates": [{"url": "https://x/t.jpg", "width": 600}]}}}}


class Reels(tg.Base):
    def setUp(self):
        self._o = vision.fetch_image
        vision.fetch_image = lambda url, **k: ("image/jpeg", b"TH")

    def tearDown(self):
        vision.fetch_image = self._o

    def share(self, iid, **kw):
        it = reel(iid, **kw)
        it["timestamp"] = int((self.T[0] + 1) * 1e6)
        self.svc.process_threads([self.thread([it])])

    def enable(self):
        self.svc.process_threads([self.thread([self.item("e", "201", "ايجة تكلم")], admins=("100", "201"))])
        self.cl.sent.clear()

    def test_info_parse(self):
        s = tg.GroupService._share_info(reel("r"))
        ok(s["kind"] == "ريلز" and s["author"] == "catpage" and "قطة" in s["caption"] and s["thumb"] == "https://x/t.jpg"
           and s["link"].endswith("/reel/ABC123/"), s)

    def test_comment_uses_caption_and_thumb_only_when_auto_on(self):
        ai = AI(["هههه القطة خسرت المعركة"])
        self.make(cfg={"reel_chance": 1.0}, ai=ai)
        self.share("r0")
        ok(not ai.calls, "auto off → silent")
        self.enable()
        self.share("r1")
        ok(ai.calls and "قطة تسقط" in ai.calls[0][0] and ai.calls[0][2].get("images") == [("image/jpeg", b"TH")], ai.calls)
        ok(self.cl.sent and "القطة" in self.cl.sent[-1]["text"])

    def test_reel_skip_and_cooldown(self):
        ai = AI(["SKIP", "تمام"])
        self.make(cfg={"reel_chance": 1.0, "reel_min_gap": 60}, ai=ai)
        self.enable()
        self.share("r1")
        ok(not self.cl.sent, "SKIP silent")
        self.share("r2")
        ok(len(ai.calls) == 1, "gap")

    def test_reply_to_reel_gives_ai_caption_and_image(self):
        ai = AI(["شكله مضحك"])
        self.make(ai=ai)
        r = reel("rr")
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة شنو هذا", replied_to_message=r)])])
        ok(ai.calls and "قطة تسقط" in (ai.calls[0][0] + ai.calls[0][1]) and ai.calls[0][2].get("images"), ai.calls[:1])


class Revive(tg.Base):
    CFG = {"revive_hours": [0, 23], "revive_idle_minutes": 90, "revive_gap_minutes": 120, "revive_daily": 3}

    def go(self, ai):
        self.make(cfg=dict(self.CFG, auto_chance=0), ai=ai)       # بدون تدخل عشوائي: الجواب الأول مخصص للإحياء
        self.svc.process_threads([self.thread([self.item("e", "201", "ايجة تكلم")], admins=("100", "201"))])
        self.svc.process_threads([self.thread([self.item("h1", "202", "هلا شباب", off=1)])])
        self.cl.sent.clear()

    def test_revive_after_idle_once_until_humans_talk(self):
        ai = AI(["مين يفضل بيتزا ولا برگر؟", "سؤال ثاني"])
        self.go(ai)
        self.adv(60 * 30)
        self.svc.tick()
        ok(not self.cl.sent, "not idle long enough")
        self.adv(60 * 70)
        self.svc.tick()
        ok(len(self.cl.sent) == 1 and "بيتزا" in self.cl.sent[0]["text"], self.cl.sent)
        self.adv(60 * 300)
        self.svc.tick()
        ok(len(self.cl.sent) == 1, "no monologue while nobody answered")
        self.svc.process_threads([self.thread([self.item("h2", "202", "برگر طبعاً", off=0)])])
        self.adv(60 * 200)
        self.svc.tick()
        ok(len(self.cl.sent) == 2, "after humans talked again, can revive again")

    def test_off_and_hours(self):
        ai = AI(["x", "y"])
        self.make(cfg=dict(self.CFG), ai=ai)
        self.svc.process_threads([self.thread([self.item("h1", "202", "هلا شباب", off=1)])])
        self.adv(60 * 200)
        self.svc.tick()
        ok(not ai.calls, "auto off → no revive")
        self.svc.process_threads([self.thread([self.item("e", "201", "ايجة تكلم", off=1)], admins=("100", "201"))])
        self.svc.cfg["revive_hours"] = [3, 4]
        self.svc._last["revive"] = 0
        self.svc.cfg["tz_offset"] = 0
        self.svc.tick()
        ok(not [c for c in ai.calls if "افتح سالفة" in c[0]], "outside hours")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
