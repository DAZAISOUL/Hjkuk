# -*- coding: utf-8 -*-
"""الهوية: ايجة (أنثى) — الاسم/النداء/الصيغة المؤنثة، والاسم القديم انشال (ما يشتغل نداء) مع بقاء متغيرات OLIVER_* احتياطية."""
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
from igcommon import TONE_GUARD, account_line  # noqa: E402

CHECKS = [0]
OLD = ("اوليفر", "أوليفر", "oliver", "Oliver")     # الاسم القديم: هنا بس لأنه نفسه يتحقق من غيابه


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
        for bad in OLD + ("Username", "Gender = Male", "رجولي", "Facial_Hair", "لحية", "شاب ", "رجل "):
            ok(bad not in p, f"leftover marker: {bad}")
        for fem in ("شابة عراقية", "بصيغة المؤنث", "مستقلة في التفكير", "تتفاعل ايجة"):
            ok(fem in p, fem)
        ok("ايجة أو ايجه" in p and "لا تصحح أحداً" in p, "both spellings accepted, no correcting people")
        ok(len(p) < 14000, "persona size sane")

    def test_default_persona_and_guard_feminine(self):
        ok("أنتِ ايجة" in group_service.DEFAULT_PERSONA)
        ok(not any(o in group_service.DEFAULT_PERSONA for o in OLD), "old name gone from default persona")
        ok("بصيغة المؤنث" in TONE_GUARD)

    def test_prefix_strip(self):
        ok(clean_reply("ايجة: هلا والله") == "هلا والله" and clean_reply("Ayja - هلا") == "هلا")

    def test_no_old_name_in_source_files(self):
        for f in ("igcommon.py", "ai_router.py", "botmemory.py", "social.py", "vision.py", "economy.py", "dm_core.py",
                  "group_service.py", "igbot.py", "persona.txt", "character.txt"):
            s = open(os.path.join(ROOT, f), encoding="utf-8").read()
            if f == "group_service.py":                    # المتغيرات القديمة OLIVER_* احتياط مقصود، غيرها لا
                s = s.replace("OLIVER_", "")
            ok(not any(o in s for o in OLD), f"old name left in {f}")


class Triggers(tg.Base):
    def test_all_spellings_trigger(self):
        ai = AI()
        self.make(ai=ai)
        names = ["ايجة", "ايجه", "إيجة", "إيجه", "ayja", "Ayja"]
        for i, n in enumerate(names):
            self.svc.process_threads([self.thread([self.item(f"t{i}", "201", f"{n} شلونك اليوم", off=i)])])
        ok(len(ai.calls) == len(names), f"{len(ai.calls)}/{len(names)}")
        ok(all("شلونك اليوم" in c["prompt"] for c in ai.calls))
        ok(self.svc.cfg["bot_display_name"] == "ايجة" and self.svc.cfg["trigger_words"] == ["ايجة", "ايجه", "ayja"])

    def test_old_name_does_not_trigger(self):
        ai = AI()
        self.make(ai=ai)
        for i, n in enumerate(OLD):
            self.svc.process_threads([self.thread([self.item(f"o{i}", "201", f"{n} شلونك اليوم", off=i)])])
        ok(not ai.calls, f"old name must not wake her: {len(ai.calls)} calls")

    def test_plain_words_dont_trigger(self):
        ai = AI()
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("x1", "201", "هاي ايجاد حل للمشكلة")])])
        ok(not ai.calls, "word merely starting with similar letters (ايجاد) must not trigger")


class EnvNames(tg.Base):
    def test_ayja_env_names(self):
        self.make(cfg={"env": {"AYJA_LOG_THREAD_ID": " L1 ", "AYJA_MEDIA_THREAD_ID": "M1",
                               "AYJA_MESSAGES_THREAD_ID": "S1", "AYJA_INACTIVITY_AUTOKICK": "1"}})
        c = self.svc.cfg
        ok(c["log_thread_id"] == "L1" and c["media_thread_id"] == "M1" and c["messages_thread_id"] == "S1", c)
        ok(c["inactivity_autokick"] is True)

    def test_legacy_env_names_still_work_and_new_wins(self):
        self.make(cfg={"env": {"OLIVER_LOG_THREAD_ID": "OLD_L", "OLIVER_MEDIA_THREAD_ID": "OLD_M",
                               "OLIVER_MESSAGES_THREAD_ID": "OLD_S", "OLIVER_INACTIVITY_AUTOKICK": "1"}})
        c = self.svc.cfg
        ok(c["log_thread_id"] == "OLD_L" and c["media_thread_id"] == "OLD_M" and c["messages_thread_id"] == "OLD_S", c)
        ok(c["inactivity_autokick"] is True, "legacy autokick var still honoured")
        self.make(cfg={"env": {"OLIVER_LOG_THREAD_ID": "OLD_L", "AYJA_LOG_THREAD_ID": "NEW_L"}})
        ok(self.svc.cfg["log_thread_id"] == "NEW_L", "AYJA_* beats OLIVER_*")

    def test_cfg_value_beats_env(self):
        self.make(cfg={"log_thread_id": "CFG", "env": {"AYJA_LOG_THREAD_ID": "ENV"}})
        ok(self.svc.cfg["log_thread_id"] == "CFG")


class AccountLine(tg.Base):
    def test_helper(self):
        ok(account_line("") == "" and account_line(None) == "")
        a = account_line("@some_user")
        ok("@some_user" in a and "@@" not in a and "اسمك ايجة" in a, a)

    def test_group_prompt_gets_real_username_from_host(self):
        self.make(ai=AI())
        s = self.svc._build_system("G1", "هلا", "201", "ana", None)
        ok(f"@{self.host.my_username}" in s and "اسمك ايجة" in s, s[-400:])
        self.host.my_username = ""
        ok("حسابك الحقيقي" not in self.svc._build_system("G1", "هلا", "201", "ana", None), "no line when unknown")

    def test_dm_prompt_gets_real_username(self):
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b.attach(ai=AI(), persona="P")
        b.my_username = "ayja_ig"
        c = dm_core.Ctx("T1", "77", "sam")
        s = b._dm_system(c)
        ok("@ayja_ig" in s and "اسمك ايجة" in s, s[-300:])
        b.my_username = ""
        ok("حسابك الحقيقي" not in b._dm_system(c))


class Dm(unittest.TestCase):
    def test_dm_parse_and_economy(self):
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b.attach(ai=AI(), persona="P")
        for n in ("ايجة", "ايجه", "إيجة", "Ayja"):
            r = b.parse({"item_type": "text", "text": f"{n} شلونك", "user_id": "5", "item_id": "i"})
            ok(r and r.get("type") == "ai" and r.get("prompt") == "شلونك", (n, r))
        for n in OLD:
            r = b.parse({"item_type": "text", "text": f"{n} شلونك", "user_id": "5", "item_id": "i"})
            ok(not (r and r.get("type") == "ai"), (n, r))
        ok(Economy.is_bot_cmd("ايجة نقاطي") and Economy.is_bot_cmd("إيجه توب"))
        ok(not Economy.is_bot_cmd("هلا شباب") and not any(Economy.is_bot_cmd(f"{n} نقاطي") for n in OLD))


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
