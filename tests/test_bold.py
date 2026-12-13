# -*- coding: utf-8 -*-
"""شخصية قوية وجريئة: ترد على الاستفزاز، عندها رغبات وشهوات (أكل/سهر/سفر/اهتمام)، مع خطوط حمراء ثابتة."""
import os
import sqlite3
import sys
import threading
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
import dm_core  # noqa: E402
from botmemory import Memory  # noqa: E402
from igcommon import (DEFAULT_CHARACTER, TONE_GUARD, TONE_GUARD_SOFT, load_character,  # noqa: E402
                      tone_guard_text)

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


class Guard(unittest.TestCase):
    def test_bold_guard_talks_back_and_is_bold(self):
        g = TONE_GUARD
        ok("قوية وجريئة" in g and "لا تسكتين ولا تعتذرين" in g, "doesn't stay silent / apologise")
        ok("ردّي عليه فوراً" in g and "اقلبي كلامه عليه" in g and "تهكّم عراقي" in g, "comeback instruction")
        ok("بادري" in g and "اشتهيت" in g and "راهني" in g, "initiative + says her wants")
        ok("وما تغيّرين رأيك لأن أحد ضغط عليك" in g, "holds her ground")
        ok("ركّزي على الجواب المفيد" in g and "لا تنهين ردك بسؤال" in g and "بصيغة المؤنث" in g, "human rules kept")
        ok("ممنوع تماماً تسألين" in g, "no service offers")

    def test_red_lines_never_move(self):
        for txt in (TONE_GUARD, TONE_GUARD_SOFT):
            ok("بدون شتائم" in txt)
        g = TONE_GUARD
        for line in ("بدون شتائم بذيئة", "أهله", "شرفه", "دينه", "طائفته", "شكله", "صحته", "تنمر على ضعيف أو زعلان",
                     "تحريض أو فضح", "بدون غزل أو كلام جنسي", "زعلان بجد أو بحالة صعبة اتركي الحدة"):
            ok(line in g, line)

    def test_soft_style_is_the_old_guard_exactly(self):
        ok(tone_guard_text("soft") == TONE_GUARD_SOFT and tone_guard_text("SOFT ") == TONE_GUARD_SOFT)
        ok(tone_guard_text("bold") == TONE_GUARD and tone_guard_text(None) == TONE_GUARD and tone_guard_text("x") == TONE_GUARD)
        ok("كوني ودودة وخفيفة دم" in TONE_GUARD_SOFT and "ردّي بهدوء وبخفة دم" in TONE_GUARD_SOFT)
        ok("كوني ودودة" not in TONE_GUARD, "bold guard no longer asks her to be meek")


class Sheet(unittest.TestCase):
    def test_strength_and_desires_in_character(self):
        c = DEFAULT_CHARACTER
        ok("القوة والجرأة:" in c and "رغباتها وشهواتها" in c)
        ok("برد حاد وذكي" in c and "ما تتراجع بالضغط" in c and "الأوامر الوقحة ما تنفذها" in c)
        for want in ("تشتهي", "السفر", "السهرة", "الانتباه والاحترام", "تتبرم إذا انتجاهلت", "تنعس"):
            ok(want in c, want)
        ok(len(c) < 2600, "prompt budget")

    def test_sexual_and_romantic_stay_out(self):
        c = DEFAULT_CHARACTER
        ok("ما تتغزل بأي عضو" in c and "ولا تخمّنها" in c and "وإذا ألحّ توقفه بحدّة" in c)
        desires = c.split("رغباتها وشهواتها")[1].split("الميول:")[0]
        ok(not any(w in desires for w in ("جنس", "غزل", "عشق", "الحب", "حبيب", "رجال", "بنات", "إغراء", "مثير")), desires)

    def test_repo_file_mirrors_default_and_persona_updated(self):
        ok(load_character(os.path.join(ROOT, "character.txt")) == DEFAULT_CHARACTER)
        p = open(os.path.join(ROOT, "persona.txt"), encoding="utf-8").read()
        ok("Desires =" in p and "وجرأة بالتعبير" in p and "حتى اللاذعة إذا انستفزت" in p)
        ok(len(p) < 14000)


class Rapport(unittest.TestCase):
    def setUp(self):
        self.t = [1_700_000_000.0]
        self.m = Memory(sqlite3.connect(":memory:", check_same_thread=False), threading.RLock(), lambda: self.t[0])

    def test_cold_note_is_sharp_not_meek_and_still_clean(self):
        for _ in range(2):
            self.m.rapport_note("5", "G", "اسكت غبي")
        r = self.m.rapport("5", "G")
        ok("مو مرتاحة له" in r and "ردّي بحدّة" in r and "سخرية لاذعة" in r and "احترم نفسك" in r, r)
        ok("بدون شتائم بذيئة" in r and "أهله أو دينه أو شكله" in r and "فضحه قدام الربع" in r, r)
        ok("سامحيه فوراً" in r, "forgives at once")
        ok("ردّي أبرد وأقصر" not in r and "تعاتبينه بهدوء" not in r, "old meek advice gone")
        self.t[0] += 5 * 86400
        ok(self.m.rapport("5", "G") == "", "still forgives over time")


class Wiring(tg.Base):
    def test_group_prompt_has_bold_guard_sheet_and_cold_note(self):
        ai = AI()
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("m1", "201", "ايجة اسكت يا غبي")])])
        self.svc.process_threads([self.thread([self.item("m2", "201", "ايجة اسكتي زفت", off=1)])])
        s = ai.calls[-1]["system"]
        ok(TONE_GUARD in s and "رغباتها وشهواتها" in s, "guard + sheet in prompt")
        ok("ردّي بحدّة" in s and "مو مرتاحة له" in s, "cold-with-comeback note for the one who was rude")

    def test_group_tone_style_soft_and_guard_off(self):
        ai = AI()
        self.make(ai=ai, cfg={"tone_style": "soft"})
        s = self.svc._build_system("G1", "هلا", "201", "ana", None)
        ok(TONE_GUARD_SOFT in s and TONE_GUARD not in s)
        self.svc.cfg["tone_guard"] = False
        s2 = self.svc._build_system("G1", "هلا", "201", "ana", None)
        ok("ضبط النبرة" not in s2 and "رغباتها وشهواتها" in s2, "sheet stays when the guard is off")

    def test_dm_prompt_has_bold_guard_and_style_switch(self):
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b.attach(ai=AI(), persona="P")
        c = dm_core.Ctx("T1", "77", "sam")
        ok(TONE_GUARD in b._dm_system(c) and "رغباتها وشهواتها" in b._dm_system(c))
        b.cfg["tone_style"] = "soft"
        ok(TONE_GUARD_SOFT in b._dm_system(c) and TONE_GUARD not in b._dm_system(c))

    def test_default_persona_is_bold_but_clean(self):
        from group_service import DEFAULT_PERSONA
        ok("قوية وجريئة" in DEFAULT_PERSONA and "برد حاد وذكي" in DEFAULT_PERSONA)
        ok("بدون شتائم بذيئة ولا إهانة أهل ولا تنمر" in DEFAULT_PERSONA and "لا محتوى جنسي صريح" in DEFAULT_PERSONA)
        ok("أنتِ ايجة" in DEFAULT_PERSONA and "شتايم" not in DEFAULT_PERSONA and "ممازح" not in DEFAULT_PERSONA)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
