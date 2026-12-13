# -*- coding: utf-8 -*-
"""وضع التدخل: يرد بدون ما أحد ينادي، حسب قرار البوت."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402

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
        self.calls.append((prompt, system, max_tokens))
        return self.answers.pop(0) if self.answers else "SKIP"


class Auto(tg.Base):
    def say(self, iid, uid, text, off=0):
        self.svc.process_threads([self.thread([self.item(iid, uid, text, off=off)])])

    def test_off_by_default_and_admin_toggle(self):
        ai = AI(["هههه صدگ"])
        self.make(cfg={"auto_chance": 1.0}, ai=ai)
        self.say("a1", "201", "شنو رايكم بالمباراة اليوم")
        ok(not ai.calls, "off by default")
        self.say("a2", "202", "اوليفر تكلم")                     # مو أدمن
        ok("للأدمن" in self.cl.sent[-1]["text"] and not self.svc._auto_on("G1"))
        self.say("a3", "100", "اوليفر تكلم")                     # الأدمن = حساب البوت نفسه مستثنى؛ نستعمل 201 كأدمن
        # ثبّت 201 أدمن
        self.svc.process_threads([self.thread([self.item("a4", "201", "اوليفر تكلم")], admins=("100", "201"))])
        ok(self.svc._auto_on("G1"), "admin enabled")

    def _enable(self):
        self.svc.process_threads([self.thread([self.item("e1", "201", "اوليفر تكلم")], admins=("100", "201"))])
        ok(self.svc._auto_on("G1"))
        self.cl.sent.clear()

    def test_replies_unless_skip_and_gap(self):
        ai = AI(["هههه صدگ", "SKIP", "تمام"])
        self.make(cfg={"auto_chance": 1.0, "auto_min_gap": 40}, ai=ai)
        self._enable()
        self.say("m1", "202", "شنو رايكم بالمباراة اليوم؟", off=1)
        ok(ai.calls and self.cl.sent and "صدگ" in self.cl.sent[-1]["text"], self.cl.sent)
        n = len(ai.calls)
        self.say("m2", "202", "والله حلوة جدا الماتش", off=2)
        ok(len(ai.calls) == n, "gap respected")
        self.adv(41)
        self.say("m3", "202", "رحت للجامعة اليوم تعبان", off=3)
        ok(len(ai.calls) == n + 1 and len(self.cl.sent) == 1, "SKIP stays silent")

    def test_gates_and_off(self):
        ai = AI(["x"] * 5)
        self.make(cfg={"auto_chance": 1.0}, ai=ai)
        self._enable()
        self.say("g1", "202", ".متابعين")
        self.say("g2", "202", "https://instagram.com/p/abc")
        self.say("g3", "202", "ok")
        ok(not ai.calls, "commands/links/short ignored")
        self.svc.process_threads([self.thread([self.item("g4", "201", "اوليفر اسكت", off=5)], admins=("100", "201"))])
        self.adv(100)
        self.say("g5", "202", "كلام عادي صار هسه", off=9)
        ok(not ai.calls, "off again")

    def test_chance_zero(self):
        ai = AI(["x"])
        self.make(cfg={"auto_chance": 0.0}, ai=ai)
        self._enable()
        self.say("z1", "202", "كلام عادي صار هسه؟", off=1)
        ok(not ai.calls)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
