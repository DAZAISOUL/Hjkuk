# -*- coding: utf-8 -*-
"""الدماغ الاجتماعي: علاقات/ريأكشنات/وعي بالوقت والغياب/ذكاء حسب السؤال."""
import base64
import os
import sqlite3
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
from ai_router import AIRouter  # noqa: E402
from botmemory import MESSAGES_DDL  # noqa: E402
from igcommon import ai_plan, time_block  # noqa: E402
from social import SocialGraph, KINDS  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def mkdb():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.executescript(MESSAGES_DDL)
    return db


class SocialUnit(unittest.TestCase):
    def setUp(self):
        self.t = [1_700_000_000.0]
        self.db = mkdb()
        self.s = SocialGraph(self.db, threading.RLock(), clock=lambda: self.t[0])

    def msgs(self, n=12):
        for i in range(n):
            uid = str(1 + i % 3)
            rt = str(1 + (i + 1) % 3) if i % 2 else None
            self.db.execute("INSERT INTO g_messages(item_id,thread_id,user_id,username,text,ts,is_bot,reply_to) "
                            "VALUES(?,?,?,?,?,?,0,?)", (f"i{i}", "T", uid, f"u{uid}", f"msg {i}", self.t[0] + i, rt))
        self.db.commit()

    def test_react_dedupe_and_emoji(self):
        ok(self.s.react("T", "m1", "2", "1", None))
        ok(not self.s.react("T", "m1", "2", "1", "😂"), "same reactor/item once")
        ok(not self.s.react("T", "m1", "1", "1"), "self ignored")
        self.s.react("T", "m2", "2", "1", "😡")
        r = self.db.execute("SELECT reacts,pos,neg FROM g_edges WHERE src='2' AND dst='1'").fetchone()
        ok(r == (2, 1, 1), r)

    def test_tone(self):
        ok(self.s.tone("تسلم حبيبي ❤") == (1, 0))
        ok(self.s.tone("اسكت غبي") == (0, 1))
        ok(self.s.tone("شلونك") == (0, 0))

    def test_digest_parse_filters_and_state(self):
        self.msgs()
        calls = []

        def ask(prompt, system):
            calls.append((prompt, system))
            return ("REL: #t1 | #t2 | صداقة | 4 | يتمازحون كثير\n"
                    "REL: #t1 | #t3 | غرام | 5 | حب\n"                       # نوع ممنوع
                    "REL: #t2 | #t3 | توتر | 3 | بسبب الدين\n"               # ملاحظة حساسة → تنمسح
                    "REL: #t9 | #t1 | صداقة | 3 | x\n"                       # رمز غير موجود
                    "REL: #t3 | #t3 | مزح | 3 | x\n"                         # نفس الشخص
                    "كلام ثاني")
        ok(self.s.digest("T", ask, tagger=lambda u: f"#t{u}", min_new=10))
        rels = {(r["a"], r["b"]): r for r in self.s.relations("T")}
        ok(set(rels) == {("1", "2"), ("2", "3")}, rels.keys())
        ok(rels[("1", "2")]["kind"] == "صداقة" and rels[("1", "2")]["strength"] == 4)
        ok(rels[("2", "3")]["note"] == "", "sensitive note dropped")
        ok("↩" in calls[0][0] and "غرام" not in calls[0][1] or "لا تستنتج علاقات غرامية" in calls[0][1])
        ok(not self.s.digest("T", ask, tagger=lambda u: f"#t{u}", min_new=10), "state: no new msgs yet")
        ok(len(calls) == 1)

    def test_merge_strengthen_replace_decay(self):
        m = self.s._merge
        m("T", "1", "2", "صداقة", 3, "")
        m("T", "1", "2", "صداقة", 3, "")
        m("T", "1", "2", "صداقة", 3, "")        # hits=3 → +1
        ok(self.s.relations("T")[0]["strength"] == 4, self.s.relations("T"))
        m("T", "1", "2", "توتر", 1, "")          # دليل أضعف يعاكس → يضعّف فقط
        r = self.s.relations("T")[0]
        ok(r["kind"] == "صداقة" and r["strength"] == 3, r)
        m("T", "1", "2", "توتر", 4, "")          # أقوى → يغيّر
        ok(self.s.relations("T")[0]["kind"] == "توتر")
        self.t[0] += 65 * 86400                  # تقادم: -2
        ok(self.s.relations("T")[0]["strength"] == 2)
        self.t[0] += 120 * 86400
        ok(self.s.relations("T") == [], "old relations fade out")

    def test_block_and_forget(self):
        self.s._merge("T", "1", "2", "صداقة", 4, "")
        self.s._merge("T", "3", "1", "توتر", 2, "")
        for _ in range(5):
            self.s.edge("T", "2", "3", replies=1)
        who = lambda u: f"<{u}>"  # noqa: E731
        b = self.s.block("T", "1", ["2", "3"], who)
        ok("<1> نحو <2>: صديق مقرب (4/5)" in b and "<3> نحو <1>" in b and "يتفاعلون كثير" in b, b)
        ok("ممنوع: تعلن الخلافات" in b, "guide included")
        ok(self.s.block("T", "1", [], who) == "", "needs ≥2 people")
        ok(self.s.block("T", "1", ["9"], who) == "", "unknown people → nothing")
        self.s.forget_user("1")
        ok(self.s.relations("T") == [] and self.s.block("T", "2", ["3"], who).count("نحو") == 0)


class AI:
    def __init__(self, ans="تمام"):
        self.ans, self.calls = ans, []

    def available(self):
        return True

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400, **kw):
        self.calls.append({"prompt": prompt, "system": system, "tier": tier, "max_tokens": max_tokens, **kw})
        return self.ans


class GroupSocial(tg.Base):
    def go(self, items, **mk):
        if not hasattr(self, "svc"):
            self.make(**mk)
        self.svc.process_threads([self.thread(items)])

    def test_reply_edge_reply_to_and_arrow(self):
        ai = AI()
        self.make(ai=ai)
        a = self.item("m1", "201", "مين يلعب اليوم", off=0)
        b = self.item("m2", "202", "انا ❤", off=1, replied_to_message={"item_id": "m1", "user_id": "201", "text": "x"})
        self.svc.process_threads([self.thread([b, a])])
        e = self.db.execute("SELECT replies,pos FROM g_edges WHERE src='202' AND dst='201'").fetchone()
        ok(e == (1, 1), e)
        ok(self.db.execute("SELECT reply_to FROM g_messages WHERE item_id='m2'").fetchone()[0] == "201")
        sysm = self.svc._build_system("G1", "هلا", "201", "ana", None)
        ok("↩" in sysm and "الوقت الحين (بغداد)" in sysm, sysm[:200])

    def test_mention_edge(self):
        self.make()
        self.svc.process_threads([self.thread([self.item("m1", "201", "شوفوا @bob شنو سوا")])])
        ok(self.db.execute("SELECT mentions FROM g_edges WHERE src='201' AND dst='202'").fetchone() == (1,))

    def test_late_reaction_on_seen_item(self):
        self.make()
        it = self.item("m1", "201", "نكتة حلوة")
        self.svc.process_threads([self.thread([it])])
        it2 = dict(it, reactions={"likes": [{"sender_id": "202"}], "emojis": [{"emoji": "😂", "sender_id": "202"}]})
        self.svc.process_threads([self.thread([it2])])
        self.svc.process_threads([self.thread([it2])])
        ok(self.db.execute("SELECT reacts FROM g_edges WHERE src='202' AND dst='201'").fetchone() == (1,), "once per person/message")

    def test_prompt_has_relations_activity_presence_and_mentions(self):
        ai = AI()
        self.make(ai=ai)
        T0 = self.T[0]
        # 202 كان غايب 6 أيام
        self.svc._log_message("old1", "G1", "202", "bob", "هلا", T0 - 6 * 86400, False)
        self.svc.process_threads([self.thread([self.item("m1", "201", "ها شباب", off=0),
                                               self.item("m2", "202", "رجعت", off=1)])])
        self.svc.social._merge("G1", "201", "202", "صداقة", 4, "يمزحون دايماً")
        s = self.svc._build_system("G1", "شنو علاقة @bob بيّه", "202", "bob", None)
        ok("صديق مقرب (4/5)" in s and "يمزحون دايماً" in s, s[-900:])
        ok("رجع بعد غياب 6 يوم" in s, s[-700:])
        ok("الأنشط بالكروب آخر 7 أيام" in s)
        ok(self.svc._mentioned_uids("G1", "شنو رايك بـ bob") == ["202"])

    def test_ai_plan_in_job(self):
        ai = AI()
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("m1", "201", "اوليفر شنو اخر اخبار الدوري اليوم؟")])])
        ok(ai.calls and ai.calls[-1].get("search") is True and ai.calls[-1]["tier"] == "strong", ai.calls[-1:])
        ai.calls.clear()
        self.svc.process_threads([self.thread([self.item("m2", "201", "اوليفر هلا", off=1)])])
        ok(ai.calls and not ai.calls[-1].get("search") and ai.calls[-1]["tier"] == "fast")
        ai.calls.clear()   # سؤال عن عضو → بدون بحث
        self.svc.process_threads([self.thread([self.item("m3", "201", "اوليفر مين هو bob بالكروب", off=2)])])
        ok(ai.calls and not ai.calls[-1].get("search"), "members question never web-searched")

    def test_forget_clears_social(self):
        self.make(ai=AI())
        self.svc.social.edge("G1", "201", "202", replies=2)
        self.svc.social._merge("G1", "201", "202", "صداقة", 3, "")
        self.svc.process_threads([self.thread([self.item("m1", "201", "اوليفر انساني")])])
        ok(self.db.execute("SELECT COUNT(*) FROM g_edges").fetchone()[0] == 0)
        ok(self.db.execute("SELECT COUNT(*) FROM g_relations").fetchone()[0] == 0)

    def test_rel_digest_runs_in_background_every_n(self):
        class RelAI(AI):
            def ask(self, prompt, system=None, **kw):
                self.calls.append({"prompt": prompt, "system": system, **kw})
                return "REL: %s | %s | مزح | 3 | يتمازحون" % (tg.GroupService._tag("201"), tg.GroupService._tag("202"))
        ai = RelAI()
        self.make(ai=ai, cfg={"rel_every": 10})
        items = [self.item(f"m{i}", "201" if i % 2 else "202", f"رسالة رقم {i}", off=i,
                           **({"replied_to_message": {"item_id": "x", "user_id": "202", "text": "y"}} if i % 2 else {}))
                 for i in range(12)]
        self.svc.process_threads([self.thread(list(reversed(items)))])
        ok(any("محلّل علاقات" in (c.get("system") or "") for c in ai.calls), [c.get("system", "")[:30] for c in ai.calls])
        rels = self.svc.social.relations("G1")
        ok(rels and rels[0]["kind"] == "مزح", rels)


class Http:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def post(self, url, headers=None, json=None, timeout=0):
        self.calls.append((url, json))
        return self.fn(url, json)


class R:
    def __init__(self, st=200, text="ok"):
        self.status_code, self.text = st, text

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}


class RouterSmart(unittest.TestCase):
    def test_search_tools_and_fallback(self):
        def fn(url, body):
            return R(400) if "tools" in body else R(200, "جواب بدون بحث")
        h = Http(fn)
        r = AIRouter(keys_text="gemini | AQ.k1 | | | strong", http=h)
        out = r.ask("شنو اخر الاخبار", search=True, tier="strong")
        ok(out == "جواب بدون بحث", out)
        ok("tools" in h.calls[0][1] and h.calls[0][1]["tools"] == [{"google_search": {}}])
        ok("tools" not in h.calls[-1][1], "retried without search")

    def test_think_low_budget(self):
        h = Http(lambda u, b: R())
        r = AIRouter(keys_text="gemini | AQ.k1 | | | strong", http=h)
        r.ask("سؤال", tier="strong", think="low", max_tokens=400)
        g = h.calls[0][1]["generationConfig"]
        ok(g["thinkingConfig"] == {"thinkingLevel": "low"} and g["maxOutputTokens"] == 400 + 1024, g)
        h.calls.clear()
        r.ask("سؤال", tier="strong", max_tokens=400)
        g = h.calls[0][1]["generationConfig"]
        ok(g["thinkingConfig"] == {"thinkingLevel": "minimal"} and g["maxOutputTokens"] == 656, g)

    def test_plan_and_time(self):
        ok(ai_plan("هلا", {}) == {"tier": "fast", "max_tokens": 300})
        p = ai_plan("وين اجدد اخبار الدوري اليوم", {})
        ok(p["tier"] == "strong" and p["search"] is True and p["think"] == "low")
        ok("search" not in ai_plan("ليش السما زرقا بالنهار؟", {}), "reasoning ≠ search")
        ok("search" not in ai_plan("اخر اخبار bob", {}, about_members=True))
        ok(ai_plan("اخر اخبار اليوم", {"smart_mode": False})["tier"] == "fast")
        tb = time_block(1_700_000_000 + 0, 3)       # 2023-11-14 22:13 UTC → 01:13 بغداد الأربعاء
        ok("الأربعاء 2023-11-15 الساعة 01:13" in tb and "بعد منتصف الليل" in tb, tb)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
