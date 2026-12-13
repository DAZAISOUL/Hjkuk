# -*- coding: utf-8 -*-
"""الهوية: ايجة (أنثى) — الاسم/النداء/الصيغة المؤنثة وتوافق الاسم القديم."""
import os
import sys
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
import dm_core  # noqa: E402
import group_service  # noqa: E402
from ai_router import clean_reply  # noqa: E402
from economy import Economy  # noqa: E402
from igcommon import TONE_GUARD  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


class AI:
    def __init__(self):
        self.calls = []

    def available(self):
        return True

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400, **kw):
        self.calls.append({"prompt": prompt, "system": system})
        return "تمام"


class Persona(unittest.TestCase):
    def test_persona_file_is_female_ayja(self):
        p = open(os.path.join(ROOT, "persona.txt"), encoding="utf-8").read()
        ok("Gender = Female" in p and "Name = Ayja" in p and "Arabic_Name = ايجة" in p)
        for bad in ("Oliver", "أوليفر", "اوليفر", "Gender = Male", "رجولي", "Facial_Hair", "لحية", "شاب ", "رجل "):
            ok(bad not in p, f"leftover male marker: {bad}")
        for fem in ("شابة عراقية", "بصيغة المؤنث", "مستقلة في التفكير", "تتفاعل ايجة"):
            ok(fem in p, fem)
        ok("ايجة أو ايجه" in p and "لا تصحح أحداً" in p, "both spellings accepted, no correcting people")
        ok(len(p) < 14000, "persona size sane")

    def test_default_persona_and_guard_feminine(self):
        ok("أنتِ ايجة" in group_service.DEFAULT_PERSONA and "أوليفر" not in group_service.DEFAULT_PERSONA)
        ok("بصيغة المؤنث" in TONE_GUARD)

    def test_prefix_strip(self):
        ok(clean_reply("ايجة: هلا والله") == "هلا والله" and clean_reply("Ayja - هلا") == "هلا")


class Triggers(tg.Base):
    def test_all_spellings_and_legacy_name_trigger(self):
        ai = AI()
        self.make(ai=ai)
        names = ["ايجة", "ايجه", "إيجة", "إيجه", "ayja", "Ayja", "اوليفر"]
        for i, n in enumerate(names):
            self.svc.process_threads([self.thread([self.item(f"t{i}", "201", f"{n} شلونك اليوم", off=i)])])
        ok(len(ai.calls) == len(names), f"{len(ai.calls)}/{len(names)}")
        ok(all("شلونك اليوم" in c["prompt"] for c in ai.calls))
        ok(self.svc.cfg["bot_display_name"] == "ايجة" and self.svc.cfg["trigger_words"][0] == "ايجة")

    def test_plain_words_dont_trigger(self):
        ai = AI()
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("x1", "201", "هاي ايجاد حل للمشكلة")])])
        ok(not ai.calls, "word merely starting with similar letters (ايجاد) must not trigger")


class Dm(unittest.TestCase):
    def test_dm_parse_and_economy(self):
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b.attach(ai=AI(), persona="P")
        for n in ("ايجة", "ايجه", "إيجة", "Ayja", "اوليفر"):
            r = b.parse({"item_type": "text", "text": f"{n} شلونك", "user_id": "5", "item_id": "i"})
            ok(r and r.get("type") == "ai" and r.get("prompt") == "شلونك", (n, r))
        ok(Economy.is_bot_cmd("ايجة نقاطي") and Economy.is_bot_cmd("إيجه توب") and Economy.is_bot_cmd("اوليفر نقاطي"))
        ok(not Economy.is_bot_cmd("هلا شباب"))


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
