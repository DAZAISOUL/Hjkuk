# -*- coding: utf-8 -*-
"""تعلّم البوت من الأعضاء: أسلوب، حقائق، مسايرة، خصوصية (نسيان)."""
import os
import sqlite3
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import test_follow_cards as tf  # noqa: E402
from botmemory import Memory  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def mem():
    return Memory(sqlite3.connect(":memory:", check_same_thread=False), threading.RLock())


class MemoryTests(unittest.TestCase):
    def test_style_learning(self):
        m = mem()
        ok(m.describe_style(m.get_profile("1", "T")) is None, "قليل الرسائل: ما نحكم")
        for t in ["هلا 😂", "ههههه شنو هذا 😂😂", "لا والله 😂", "اي ههه", "شلونك؟ 😂", "تمام 😂", "ههههه"]:
            m.observe("1", "T", "ali", t)
        d = m.describe_style(m.get_profile("1", "T"))
        ok("قصيرة جداً" in d and "الايموجي" in d and "يضحك" in d and "جديد عليك" in d, d)
        long = "هذا كلام طويل جداً عن موضوع مهم " * 6
        for _ in range(40):
            m.observe("2", "T", "bob", long + " ok english words here")
        d2 = m.describe_style(m.get_profile("2", "T"))
        ok("طويلة" in d2 and "الايموجي" not in d2.replace("نادراً يستعمل ايموجي", ""), d2)
        m.observe("3", "T", "x", ".امر")
        ok(m.get_profile("3", "T") is None, "الأوامر ما تنحسب")
        for _ in range(30):
            m.bump_ask("2", "T")
        ok("صديق قديم" in m.describe_style(m.get_profile("2", "T")))

    def test_facts_filter_cap_forget(self):
        m = mem()
        ok(m.add_user_fact("1", "T", "يحب الهلال ويتابع الدوري"))
        for bad in ("رقمه 07701234567", "عنده مرض السكر", "عنوانه شارع كذا", "دينه كذا", "ab"):
            ok(not m.add_user_fact("1", "T", bad), bad)
        for i in range(20):
            m.add_user_fact("1", "T", f"يحب لعبة رقم{i} كثير")
        ok(len(m.get_user_facts("1", "T", 50)) == 12, "سقف 12")
        m.add_alias("1", "ابو علي")
        m.observe("1", "T", "ali", "هلا والله فيك")
        ok(m.forget_user("1") and m.get_user_facts("1", "T") == [] and m.get_profile("1", "T") is None and m.get_alias("1") is None)

    def test_digest_extracts_user_facts_by_tag(self):
        m = mem()
        for i in range(70):
            m.db.execute("INSERT INTO g_messages(item_id,thread_id,user_id,username,text,ts,is_bot,is_reply) VALUES(?,?,?,?,?,?,0,0)",
                         (f"i{i}", "T", "10" if i % 2 else "20", "aa" if i % 2 else "bb", f"رسالة {i}", float(i)))
        m.db.commit()
        seen = {}

        def ask(prompt, system):
            seen["p"], seen["s"] = prompt, system
            return "FACT: الكروب يحب كرة القدم\nUSER: #t10 | يحب الهلال ويلعب بابجي\nUSER: #zzz | وهمي\nUSER: #t20 | رقمه 07701234567"
        ok(m.digest("T", ask, min_new=60, tagger=lambda u: f"#t{u}"))
        ok("#t10 @aa" in seen["p"] and "USER:" in seen["s"] and "ممنوع الحساس" in seen["s"])
        ok(m.get_user_facts("10", "T") == ["يحب الهلال ويلعب بابجي"] and m.get_user_facts("20", "T") == [], "حساس/وهمي ما ينحفظ")


class NoHelpOffers(unittest.TestCase):
    def test_trailing_offers_removed(self):
        from ai_router import clean_reply
        ok(clean_reply("هلا والله، شلونك؟ محتاج شي معين أو كدرت أساعدك بشي اليوم؟") == "هلا والله، شلونك؟")
        ok(clean_reply("هلا شلونك؟ تكدر تقولي شنو تحتاج، أساعدك بكل سرور") == "هلا شلونك؟")
        ok(clean_reply("اكو شي جديد؟ ههه") == "اكو شي جديد؟ ههه", "أسئلة عادية تبقى")
        ok(clean_reply("محتاج شي؟") == "محتاج شي؟", "لو هي كل الرد ما نفرغه")
        ok(clean_reply("تمام الحمدلله. وانت شخبارك؟") == "تمام الحمدلله. وانت شخبارك؟")
        from igcommon import TONE_GUARD
        ok("ممنوع تماماً تسأل" in TONE_GUARD)


class GroupLearning(tf.Base):
    def setUp(self):
        super().setUp()
        self.svc.memory = Memory(self.db, self.svc.lock)

    def test_prompt_has_learned_style_and_warmth(self):
        for t in ["هلا 😂", "ههههه شنو هذا 😂😂", "لا والله 😂", "اي ههه", "شلونك؟ 😂", "تمام 😂"]:
            self.say(t, uid="201")
        self.svc.memory.add_user_fact("201", "G1", "يحب الهلال")
        sysmsg = self.svc._build_system("G1", "هلا", "201", "user1", None)
        ok("عن السائل الحالي (تعلّمته من كلامه)" in sysmsg and "أسلوبه:" in sysmsg and "يحب الهلال" in sysmsg, sysmsg[-900:])
        ok("سايره" in sysmsg and "شجّعه بصدق" in sysmsg and "المدح يكون صادق" in sysmsg, "تعليمات المسايرة")
        other = self.svc._build_system("G1", "هلا", "202", "user2", None)
        ok("يحب الهلال" not in other, "ما يتسرب لعضو ثاني")

    def test_forget_command(self):
        self.svc.memory.add_user_fact("201", "G1", "يحب الهلال")
        self.say("اوليفر انساني", uid="201")
        ok(self.svc.memory.get_user_facts("201", "G1") == [], "انمسح")
        ok(any("مسحت كل اللي أعرفه" in t for t in self.cl.texts("G1")), self.cl.texts("G1"))


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=0).result
    print(f"{CHECKS[0]} checks passed" if r.wasSuccessful() else "FAILED")
    sys.exit(0 if r.wasSuccessful() else 1)
