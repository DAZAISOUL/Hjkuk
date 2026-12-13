# -*- coding: utf-8 -*-
"""ورقة الشخصية (يحب/يكره/ميول/حدود) + ود البوت تجاه الأعضاء."""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
from botmemory import Memory  # noqa: E402
from igcommon import DEFAULT_CHARACTER, load_character  # noqa: E402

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


class Sheet(unittest.TestCase):
    def test_default_content_and_boundaries(self):
        c = DEFAULT_CHARACTER
        ok("تحب:" in c and "تكره:" in c and "ثنائية الميول" in c)
        ok("ما تتغزل بأي عضو" in c and "ولا تخمّنها" in c, "no flirting / no guessing members' orientation")
        ok("ذكاء اصطناعي" in c and "ما تنكر" in c, "never denies being AI when sincerely asked")
        ok("بصيغة المؤنث" in c, "feminine self-reference")
        ok(len(c) < 2600, "prompt budget")

    def test_loader_file_missing_empty_custom(self):
        ok(load_character("/nonexistent/c.txt") == DEFAULT_CHARACTER)
        ok(load_character(None) == DEFAULT_CHARACTER)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.txt")
            open(p, "w", encoding="utf-8").write("تحب القهوة")
            ok(load_character(p) == "تحب القهوة")
            open(p, "w", encoding="utf-8").write("")
            ok(load_character(p) == "", "empty file disables it")
        repo = os.path.join(os.path.dirname(HERE), "character.txt")
        ok(load_character(repo) == DEFAULT_CHARACTER, "repo character.txt matches default")


class Rapport(unittest.TestCase):
    def setUp(self):
        self.t = [1_700_000_000.0]
        self.m = Memory(sqlite3.connect(":memory:", check_same_thread=False), threading.RLock(), lambda: self.t[0])

    def say(self, text, n=1):
        for _ in range(n):
            self.m.rapport_note("5", "G", text)

    def test_neutral_then_warm_then_close(self):
        ok(self.m.rapport("5", "G") == "")
        self.say("شلونك")
        ok(self.m.rapport("5", "G") == "")
        self.say("تسلم حبيبي ❤", 3)
        ok("تعرفينه وتحبينه" in self.m.rapport("5", "G"), self.m.rapport("5", "G"))
        self.say("شكراً", 2)
        self.say("يسلمو ايدك", 3)
        ok("قريبة منه وتحبينه" in self.m.rapport("5", "G"), self.m.rapport("5", "G"))

    def test_rude_cold_forgiveness_and_no_bullying_instruction(self):
        self.say("اسكت غبي", 2)
        r = self.m.rapport("5", "G")
        ok("مو مرتاحة له" in r and "بدون شتائم بذيئة" in r and "سامحيه فوراً" in r and "ردّي بحدّة" in r, r)
        self.t[0] += 5 * 86400                      # يسامح (كل يومين -1)
        ok(self.m.rapport("5", "G") == "", "forgiven after a few days")

    def test_banter_between_friends_is_not_rude(self):
        self.say("تسلم حبيبي", 4)                    # ألفة
        self.say("ولك غبي هههه", 3)
        ok("قريبة" in self.m.rapport("5", "G") or "تحبينه" in self.m.rapport("5", "G"), self.m.rapport("5", "G"))
        self.say("اسكت غبي ❤")                       # خليط مدح وسب = مزح
        ok("مو مرتاحة" not in self.m.rapport("5", "G"))

    def test_forget_and_scoping(self):
        self.say("اسكت غبي", 2)
        ok(self.m.rapport("5", "OTHER") == "", "per-thread")
        self.m.forget_user("5")
        ok(self.m.rapport("5", "G") == "")


class GroupPrompt(tg.Base):
    def test_system_has_sheet_and_rapport(self):
        ai = AI()
        self.make(ai=ai)
        ok(self.svc.character == DEFAULT_CHARACTER or self.svc.character, "loaded")
        s = self.svc._build_system("G1", "هلا", "201", "ana", None)
        ok("ثنائية الميول" in s and "تحب:" in s, "sheet in prompt")
        self.svc.process_threads([self.thread([self.item("m1", "201", "ايجة اسكت يا غبي")])])
        ok("مو مرتاحة له" in ai.calls[-1]["system"], ai.calls[-1]["system"][-600:])
        ai.calls.clear()
        self.svc.process_threads([self.thread([self.item("m2", "202", "ايجة هلا", off=1)])])
        ok("مو مرتاحة له" not in ai.calls[-1]["system"], "rapport is per member")

    def test_character_disabled_by_empty_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.txt")
            open(p, "w").write("")
            self.make(cfg={"character_path": p}, ai=AI())
            ok("ثنائية الميول" not in self.svc._build_system("G1", "هلا", "201", "ana", None))


class DmSheet(unittest.TestCase):
    def test_dm_system_has_sheet_and_rapport(self):
        import dm_core
        from types import SimpleNamespace
        ai = AI()
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        mem = Memory(sqlite3.connect(":memory:", check_same_thread=False), threading.RLock())
        b.attach(groups=SimpleNamespace(memory=mem), ai=ai, persona="P")
        ok(b.character == DEFAULT_CHARACTER, "default character attached")
        b.send_text = lambda tid, text, **k: None
        c = dm_core.Ctx("T1", "77", "sam")
        b.start_ai(c, "اسكت يا غبي")
        b.start_ai(c, "اسكت يا زفت")
        b.start_ai(c, "هلا")
        sysm = ai.calls[-1]["system"]
        ok("ثنائية الميول" in sysm and "مو مرتاحة له" in sysm, sysm[-500:])
        b2 = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b2.attach(groups=SimpleNamespace(memory=mem), ai=ai, persona="P", character="")
        ok("ثنائية الميول" not in b2._dm_system(c), "empty character disables")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
