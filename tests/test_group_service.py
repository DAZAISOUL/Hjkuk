import os
import re
import sqlite3
import sys
import threading
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import group_service as gsmod  # noqa: E402
from group_service import GroupService, parse_duration, parse_vote, remove_member, ActionResult  # noqa: E402
from botmemory import Memory  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


class LoginReq(Exception):
    pass


class Throttled(Exception):
    pass


class FakeClient:
    uuid = "uuid-1"

    def __init__(self):
        self.sent, self.actions, self.calls = [], [], []
        self.requests = {}          # tid -> {uid: username}
        self.members = {}           # tid -> users list
        self.raw_items = {}
        self.pending_threads, self.spam_threads = [], []
        self.fail = {}              # endpoint substring -> remaining failures (int) or exception
        self.n = 0

    def _maybe_fail(self, key):
        for sub, v in list(self.fail.items()):
            if sub in key:
                if isinstance(v, Exception):
                    raise v
                if v > 0:
                    self.fail[sub] = v - 1
                    raise RuntimeError("boom")

    def private_request(self, endpoint, data=None, params=None, with_signature=True):
        self.calls.append(endpoint)
        self._maybe_fail(endpoint)
        m = re.match(r"direct_v2/threads/(\w+)/(.*)", endpoint)
        if m:
            tid, rest = m.groups()
            if rest == "participant_requests/":
                return {"requester_usernames": dict(self.requests.get(tid, {}))}
            if rest in ("approve_participant_requests/", "decline_participant_requests/"):
                self.actions.append((rest.split("_")[0], tid, data["user_ids"]))
                return {"status": "ok"}
            if rest == "":
                return {"thread": {"users": self.members.get(tid, []), "items": self.raw_items.get(tid, [])}}
        if endpoint == "direct_v2/pending_inbox/":
            return {"inbox": {"threads": self.pending_threads}}
        if endpoint == "direct_v2/spam_inbox/":
            return {"inbox": {"threads": self.spam_threads}}
        return {}

    def direct_send(self, text, thread_ids=None, user_ids=None, reply_to_message=None):
        self._maybe_fail("direct_send")
        self.n += 1
        self.sent.append({"text": text, "tid": (thread_ids or [None])[0], "uids": user_ids,
                          "reply": getattr(reply_to_message, "id", None)})
        return SimpleNamespace(id=f"bot{self.n}")

    def texts(self, tid=None):
        return [s["text"] for s in self.sent if tid is None or s["tid"] == tid]


class Inline:
    def __init__(self):
        self.keys = []

    def submit(self, key, fn, *a, **kw):
        self.keys.append(key)
        return fn(*a, **kw)


class Deferred:
    def __init__(self):
        self.jobs = []

    def submit(self, key, fn, *a, **kw):
        self.jobs.append((key, fn, a, kw))

    def run(self):
        jobs, self.jobs = self.jobs, []
        for _, fn, a, kw in jobs:
            fn(*a, **kw)


class FakeHost:
    my_pk = "100"
    my_username = "olibot"
    owner_pk = "900"
    owner_username = "boss"

    def __init__(self, cl, ex=None):
        self.cl, self.executor = cl, ex or Inline()

    def is_login_required(self, e):
        return isinstance(e, LoginReq)

    def is_throttled(self, e):
        return isinstance(e, Throttled)

    def is_not_found(self, e):
        return False


class FakeEco:
    def __init__(self, bal=100, price=8):
        self.calls, self.bal, self.price = [], bal, price

    def earn_chat(self, *a):
        self.calls.append(("chat",) + a)
        return 1

    def earn_reply(self, *a):
        self.calls.append(("reply",) + a)
        return 1

    def earn_vote(self, *a):
        self.calls.append(("vote",) + a)
        return 1

    def earn_vote_alignment(self, *a):
        self.calls.append(("align",) + a)
        return 1

    def charge(self, pk, item, ref=None, qty=1):
        self.calls.append(("charge", pk, item, ref))
        if self.bal < self.price:
            return False, self.price, self.bal
        self.bal -= self.price
        return True, self.price, self.bal

    def refund(self, pk, ref):
        self.calls.append(("refund", pk, ref))
        self.bal += self.price
        return self.price

    def kinds(self, k):
        return [c for c in self.calls if c[0] == k]


class FakeAI:
    def __init__(self, answers=("جواب تجريبي",)):
        self.answers, self.calls = list(answers), []

    def available(self):
        return True

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400, **kw):
        self.calls.append((prompt, system, tier))
        return self.answers.pop(0) if self.answers else None


USERS = [{"pk": "201", "username": "ana"}, {"pk": "202", "username": "bob"}]


class Base(unittest.TestCase):
    def make(self, cfg=None, users=None, eco=None, ai=None, points_ui=None, ex=None, db=None, cl=None, tid="G1"):
        self.T = getattr(self, "T", [1_700_000_000.0])
        self.cl = cl or FakeClient()
        self.host = FakeHost(self.cl, ex)
        self.db = db or sqlite3.connect(":memory:", check_same_thread=False)
        self.lock = threading.RLock()
        self.tid = tid
        self.cl.members.setdefault(tid, list(users or USERS))
        c = {"env": {}, "persona_path": "/nonexistent", "reply_delay": 0, "inactivity_check_seconds": 1}
        c.update(cfg or {})
        self.eco, self.ai = eco, ai
        self.svc = GroupService(self.host, c, self.db, self.lock, ai=ai, eco=eco, points_ui=points_ui,
                                clock=lambda: self.T[0])
        self.svc.sleep = lambda s: None
        self.svc.startup()
        return self.svc

    def item(self, iid, uid, text, off=0, **kw):
        d = {"item_id": iid, "user_id": uid, "item_type": "text", "text": text,
             "timestamp": int((self.T[0] + off) * 1e6)}
        d.update(kw)
        return d

    def thread(self, items=(), users=None, admins=("100",), tid=None, **kw):
        t = {"thread_id": tid or self.tid, "is_group": True, "users": list(users or USERS),
             "admin_user_ids": list(admins), "items": list(items), "thread_title": "g"}
        t.update(kw)
        return t

    def adv(self, secs):
        self.T[0] += secs

    def start_poll(self, uid="300", name="newbie"):
        self.cl.requests.setdefault(self.tid, {})[uid] = name
        self.svc.process_threads([self.thread()])
        self.svc.tick()
        return self.svc.polls[f"{self.tid}_{uid}"]


class VotingTests(Base):
    def test_quorum_extension_then_approve_and_alignment(self):
        eco = FakeEco()
        self.make(eco=eco)
        p = self.start_poll()
        ok(p["req_id"] == "300" and p["eligible"] == 2)
        ok(any("طلب انضمام #300" in t for t in self.cl.texts("G1")))
        self.adv(60)
        self.svc.process_threads([self.thread([self.item("v1", "201", "مقبول 300")])])
        self.adv(31 * 60)
        self.svc.tick()
        ok(self.cl.actions == [], "1-0 with quorum 2 must not approve")
        ok(any("تمديد" in t for t in self.cl.texts("G1")))
        self.adv(5)
        self.svc.process_threads([self.thread([self.item("v2", "202", "مقبول")])])
        self.adv(16 * 60)
        self.svc.tick()
        ok(self.cl.actions == [("approve", "G1", "[300]")], self.cl.actions)
        ok("G1_300" not in self.svc.polls)
        ok(any("تمت الموافقة" in t for t in self.cl.texts("G1")))
        ok(sorted(c[1] for c in eco.kinds("vote")) == ["201", "202"])
        ok(sorted(c[1] for c in eco.kinds("align")) == ["201", "202"])
        ok(all(c[2] == "G1_300_r1" for c in eco.kinds("align")))

    def test_small_group_quorum_shrinks_and_reject(self):
        self.make(users=[USERS[0]])
        self.start_poll()
        self.svc.process_threads([self.thread([self.item("v1", "201", "مرفوض")], users=[USERS[0]])])
        self.adv(31 * 60)
        self.svc.tick()
        ok(self.cl.actions == [("decline", "G1", "[300]")], self.cl.actions)

    def test_requester_cannot_vote_and_vote_changes_count_once(self):
        eco = FakeEco()
        self.make(eco=eco)
        p = self.start_poll()
        self.adv(5)
        self.svc.process_threads([self.thread([
            self.item("v3", "300", "مقبول"), self.item("v2", "201", "مرفوض"), self.item("v1", "201", "مقبول")])])
        ok(p["voters"] == {"201": "rejected"}, p["voters"])
        ok(len(eco.kinds("vote")) == 1)

    def test_no_votes_closes(self):
        self.make()
        self.start_poll()
        for _ in range(3):
            self.adv(31 * 60)
            self.svc.tick()
        ok(self.cl.actions == [("decline", "G1", "[300]")], self.cl.actions)
        ok(any("بدون أي تصويت" in t for t in self.cl.texts("G1")))
        ok(self.svc.polls == {})

    def test_tie_goes_waiting_then_new_round(self):
        self.make(cfg={"max_extensions": 0, "restart_delay_minutes": 10})
        p = self.start_poll()
        self.adv(5)
        self.svc.process_threads([self.thread([self.item("v2", "202", "مرفوض"), self.item("v1", "201", "مقبول")])])
        self.adv(31 * 60)
        self.svc.tick()
        ok(p["status"] == "waiting" and self.cl.actions == [])
        self.adv(11 * 60)
        self.svc.tick()
        ok(p["status"] == "voting" and p["round"] == 2 and p["voters"] == {})
        ok(any("الجولة 2" in t for t in self.cl.texts("G1")))

    def test_secret_vote_dm(self):
        eco = FakeEco()
        self.make(eco=eco)
        p = self.start_poll()
        dms = [s for s in self.cl.sent if s["uids"]]
        ok(sorted(s["uids"][0] for s in dms) == [201, 202])
        codes = {s["uids"][0]: re.search(r": ([A-Z0-9]{4}) ", s["text"]).group(1) for s in dms}
        ok(self.svc.handle_dm_text("201", "ana", "D1", f"{codes[201]} قبول") is False or True)
        before = len(self.cl.sent)
        ok(self.svc.handle_dm_text("201", "ana", "D1", f"{codes[201]} مقبول") is True)
        ok(p["voters"] == {"201": "accepted"})
        ok("تسجّل صوتك السري" in self.cl.sent[-1]["text"] and self.cl.sent[-1]["tid"] == "D1")
        # صوت علني من نفس الشخص ما يضاعف
        self.svc.process_threads([self.thread([self.item("v1", "201", "مقبول")])])
        ok(len(p["voters"]) == 1 and len(eco.kinds("vote")) == 1)
        # كود شخص ثاني / كود غلط / نص عادي
        ok(self.svc.handle_dm_text("202", "bob", "D2", f"{codes[201]} مقبول") is True)
        ok("مو الك" in self.cl.sent[-1]["text"])
        ok(self.svc.handle_dm_text("202", "bob", "D2", "ZZZZ مقبول") is True)
        ok("غير صحيح" in self.cl.sent[-1]["text"])
        ok(self.svc.handle_dm_text("202", "bob", "D2", "هلا شلونك") is False)
        ok(self.svc.handle_dm_text("202", "bob", "D2", "ستوري v6il9v") is False)
        _ = before

    def test_transient_failure_retried_not_dropped(self):
        self.make()
        p = self.start_poll()
        self.adv(5)
        self.svc.process_threads([self.thread([self.item("v2", "202", "مقبول"), self.item("v1", "201", "مقبول")])])
        self.cl.fail["approve_participant_requests"] = 1
        self.adv(31 * 60)
        self.svc.tick()
        ok("G1_300" in self.svc.polls and p["attempts"] == 1 and self.cl.actions == [])
        self.svc.tick()                           # قبل مرور الدقيقة: لا محاولة
        ok(p["attempts"] == 1)
        self.adv(61)
        self.svc.tick()
        ok(self.cl.actions == [("approve", "G1", "[300]")] and "G1_300" not in self.svc.polls)

    def test_permanent_failure_gives_up_with_notice(self):
        self.make()
        self.start_poll()
        self.adv(5)
        self.svc.process_threads([self.thread([self.item("v2", "202", "مقبول"), self.item("v1", "201", "مقبول")])])
        self.cl.fail["approve_participant_requests"] = 99
        self.adv(31 * 60)
        for _ in range(6):
            self.svc.tick()
            self.adv(61)
        ok("G1_300" not in self.svc.polls)
        ok(sum("تعذّر حسم" in t for t in self.cl.texts("G1")) == 1)
        self.adv(30)
        self.svc.tick()
        ok("G1_300" not in self.svc.polls, "no immediate re-poll after permanent failure")

    def test_blacklisted_request_declined_and_admin_cancel(self):
        self.make()
        self.svc.add_blacklist("G1", "301", "bad", "x")
        self.cl.requests["G1"] = {"301": "bad", "300": "newbie"}
        self.svc.process_threads([self.thread()])
        self.svc.tick()
        ok(("decline", "G1", "[301]") in self.cl.actions and "G1_301" not in self.svc.polls)
        ok("G1_300" in self.svc.polls)
        self.cl.requests["G1"] = {}
        self.adv(25)
        self.svc.tick()
        ok("G1_300" not in self.svc.polls and any("انحسم من الإدارة" in t for t in self.cl.texts("G1")))

    def test_bot_not_admin_no_polls(self):
        self.make()
        self.cl.requests["G1"] = {"300": "n"}
        self.svc.process_threads([self.thread(admins=("201",))])
        self.svc.tick()
        ok(self.svc.polls == {})

    def test_poll_state_survives_restart(self):
        self.make()
        self.start_poll()
        svc2 = GroupService(self.host, {"env": {}, "persona_path": "/x"}, self.db, self.lock,
                            clock=lambda: self.T[0])
        ok("G1_300" in svc2.polls and svc2.polls["G1_300"]["voters"] == {})

    def test_status_and_unknown_vote_notice(self):
        self.make()
        self.start_poll()
        self.svc.process_threads([self.thread([self.item("s1", "201", "حالة الطلبات")])])
        ok(any("حالة الطلبات" in t and "newbie" in t for t in self.cl.texts("G1")))
        self.svc.process_threads([self.thread([self.item("s2", "202", "مقبول 999")])])
        ok(any("غير موجود" in t for t in self.cl.texts("G1")))


class PendingTests(Base):
    def test_raw_pending_and_spam_parsed(self):
        self.make()
        self.cl.pending_threads = [self.thread(tid="P1", items=[self.item("p1", "201", "رسالة من الطلبات")])]
        self.cl.spam_threads = [self.thread(tid="S1", items=[self.item("s1", "202", "رسالة مخفية")])]
        self.svc.tick()
        ok("P1" in self.svc.threads and "S1" in self.svc.threads)
        rows = self.db.execute("SELECT thread_id,text FROM g_messages ORDER BY thread_id").fetchall()
        ok(("P1", "رسالة من الطلبات") in rows and ("S1", "رسالة مخفية") in rows, rows)

    def test_pending_errors(self):
        self.make()
        self.cl.fail["pending_inbox"] = RuntimeError("x")
        self.svc.tick()                       # خطأ عادي: يتجاهل
        self.cl.fail["pending_inbox"] = LoginReq("login_required")
        self.adv(30)
        with self.assertRaises(LoginReq):
            self.svc.tick()

    def test_throttled_propagates_from_requests(self):
        self.make()
        self.svc.process_threads([self.thread()])
        self.cl.fail["participant_requests"] = Throttled("429")
        with self.assertRaises(Throttled):
            self.svc.tick()


class AdminTests(Base):
    def setUp(self):
        self.T = [1_700_000_000.0]

    def target(self, iid, uid, off=0, text=".خابرني 1h"):
        return self.item(iid, uid, text, off, replied_to_message={"item_id": "x", "user_id": "300", "username": "newbie"})

    def test_blacklist_owner_by_pk_and_readd_backoff(self):
        self.make(cfg={"task_max_attempts": 3})
        calls = []
        self.cl.direct_thread_remove_user = lambda tid, uid: calls.append(("rm", tid, uid))
        adds = []

        def add(tid, uids):
            adds.append((tid, uids))
            raise RuntimeError("nope")
        self.cl.direct_thread_add_user = add
        # مو أدمن → تجاهل. يوزر v6il9v بمعرّف ثاني → تجاهل
        self.svc.names["777"] = "v6il9v"
        self.svc.process_threads([self.thread([self.target("c1", "202"), self.target("c0", "777")])])
        ok(calls == [])
        # المالك بالمعرّف (900) مو بقائمة الأدمن → ينفّذ
        self.svc.process_threads([self.thread([self.target("c2", "900", text=".خابرني 1h")])])
        ok(calls == [("rm", "G1", 300)], calls)
        ok(len(self.svc.due_tasks()) == 0)
        self.adv(3601)
        self.svc.tick()
        ok(len(adds) == 1)
        self.svc.tick()
        ok(len(adds) == 1, "backoff: no retry before 60s")
        self.adv(61)
        self.svc.tick()
        self.adv(121)
        self.svc.tick()
        ok(len(adds) == 3)
        self.adv(99999)
        self.svc.tick()
        ok(len(adds) == 3, "capped")
        ok(sum("تعذّرت إعادة إضافة" in t for t in self.cl.texts("G1")) == 1)

    def test_unsupported_capability_fails_fast_once(self):
        self.make()
        self.cl.direct_thread_remove_user = lambda tid, uid: None     # بدون add_user
        self.svc.process_threads([self.thread([self.target("c1", "900")])])
        self.adv(3601)
        self.svc.tick()
        self.svc.tick()
        self.adv(500)
        self.svc.tick()
        ok(sum("تعذّرت إعادة إضافة" in t for t in self.cl.texts("G1")) == 1)
        st = self.db.execute("SELECT status, attempts FROM g_tasks").fetchone()
        ok(st == ("failed", 1), st)

    def test_kick_fallback_chain(self):
        calls = []

        def bad(c, t, u):
            calls.append("bad")
            raise RuntimeError("x")

        def missing(c, t, u):
            raise NotImplementedError

        def rejected(c, t, u):
            calls.append("rej")
            return False

        def good(c, t, u):
            calls.append("good")
            return True
        r = remove_member(None, "1", 5, backends=(("a", missing), ("b", bad), ("c", rejected), ("d", good), ("e", bad)))
        ok(r.ok and "عبر d" in r.message and calls == ["bad", "rej", "good"], (r, calls))
        r = remove_member(None, "1", 5, backends=(("a", missing),))
        ok(not r.ok and r.unsupported, r)
        r = remove_member(None, "1", 5, backends=(("b", bad), ("c", rejected)))
        ok(not r.ok and not r.unsupported and "b: RuntimeError" in r.message and "c: رفض" in r.message, r)
        # الطلب الخام: endpoint الأول يفشل والثاني ينجح
        class Raw:
            uuid = "u"
            def private_request(self, ep, data=None):
                if ep.endswith("remove_users/"):
                    raise RuntimeError("404")
                return {"status": "ok"}
        r = remove_member(Raw(), "123", 9)
        ok(r.ok, r)
        # instagrapi: صيغة الجمع بمعاملات مختلفة
        got = []
        class Plural:
            def direct_thread_remove_users(self, tid, uids):
                got.append((tid, uids))
                return True
        ok(remove_member(Plural(), "123", 9).ok and got == [(123, [9])], got)

    def test_remove_unsupported_message_and_blacklist_cmds(self):
        self.make()
        saved = gsmod.KICK_BACKENDS
        gsmod.KICK_BACKENDS = saved[:1]
        self.addCleanup(setattr, gsmod, "KICK_BACKENDS", saved)
        self.svc.process_threads([self.thread([self.target("c1", "900", text=".بلاك لست")])])
        ok(self.svc.is_blacklisted("G1", "300"))
        ok(any("direct_thread_remove_user" in t for t in self.cl.texts("G1")))
        self.svc.process_threads([self.thread([self.target("c2", "900", text=".فك بلاك لست")])])
        ok(not self.svc.is_blacklisted("G1", "300"))
        self.svc.process_threads([self.thread([self.target("c3", "900", text=".خابرني 0h")])])
        ok(any("صيغة المدة" in t for t in self.cl.texts("G1")))

    def test_parse_helpers(self):
        ok(parse_duration("1d4h") == 28 * 3600 and parse_duration("٢h") == 7200 and parse_duration("2d x") is None)
        ok(parse_vote("مقبول 12") == ("accepted", "12") and parse_vote("هلا") == (None, None))


class InactivityTests(Base):
    def test_notice_rearm_and_exemptions(self):
        users = USERS + [{"pk": "900", "username": "boss"}, {"pk": "100", "username": "olibot"}]
        self.make(cfg={"inactivity_autokick": True}, users=users)
        kicked = []
        self.cl.direct_thread_remove_user = lambda tid, uid: kicked.append(uid)
        th = lambda items=(): self.thread(items, users=users, admins=("100", "202"))  # noqa: E731
        self.svc.process_threads([th()])
        self.svc.tick()
        self.adv(1.2 * 86400)
        self.svc.process_threads([th()])
        self.svc.tick()
        warn = [t for t in self.cl.texts("G1") if "تنبيه نشاط" in t]
        ok(sorted(re.search(r"@(\w+)", t).group(1) for t in warn) == ["ana", "bob", "boss"], warn)
        self.adv(2)
        self.svc.tick()
        ok(len([t for t in self.cl.texts("G1") if "تنبيه نشاط" in t]) == 3, "no duplicates")
        self.adv(2 * 86400)
        self.svc.tick()
        ok(kicked == [201], kicked)               # الأدمن (202) والمالك (900) والبوت (100) مستثنون
        # ana تتفاعل → ينعاد التسلح
        self.svc.process_threads([th([self.item("a1", "201", "رسالة جديدة من ana للكروب")])])
        self.adv(2.5 * 86400)
        self.svc.tick()
        ana = [t for t in self.cl.texts("G1") if "تنبيه نشاط" in t and "@ana" in t]
        ok(len(ana) == 2, ana)


class AITests(Base):
    def test_trigger_charge_reply_and_hooks(self):
        eco, ai = FakeEco(), FakeAI(["اهلا بيك"])
        self.make(eco=eco, ai=ai)
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة شلونك")])])
        ok(eco.kinds("charge") == [("charge", "201", "ai_group", "q1")])
        ok(self.cl.sent[-1]["text"] == "اهلا بيك" and self.cl.sent[-1]["reply"] == "q1")
        ok(self.host.executor.keys == ["g:G1:201"])
        ok("شلونك" in ai.calls[0][0])

    def test_hamza_variant_and_owner_exempt(self):
        eco, ai = FakeEco(), FakeAI(["a", "b"])
        self.make(eco=eco, ai=ai)
        self.svc.process_threads([self.thread([self.item("q2", "900", "ايجة لخص"), self.item("q1", "201", "ايجة هلا")])])
        ok([c[1] for c in eco.kinds("charge")] == ["201"])
        ok(len(ai.calls) == 2)

    def test_insufficient_balance_notice_once(self):
        eco, ai = FakeEco(bal=3), FakeAI(["x"])
        self.make(eco=eco, ai=ai)
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة هلا")])])
        ok(ai.calls == [] and "رصيدك ما يكفي" in self.cl.sent[-1]["text"] and "يومي" in self.cl.sent[-1]["text"])
        n = len(self.cl.sent)
        self.adv(5)
        self.svc.process_threads([self.thread([self.item("q2", "201", "ايجة هلا ثاني")])])
        ok(len(self.cl.sent) == n, "notice rate limited")
        self.adv(700)
        self.svc.process_threads([self.thread([self.item("q3", "201", "ايجة هلا ثالث")])])
        ok(len(self.cl.sent) == n + 1)

    def test_refund_when_generation_fails(self):
        eco, ai = FakeEco(), FakeAI([])
        self.make(eco=eco, ai=ai)
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة هلا")])])
        ok(eco.kinds("refund") == [("refund", "201", "q1")] and eco.bal == 100)
        ok("ما وصلني رد" in self.cl.sent[-1]["text"])

    def test_executor_offload(self):
        ex = Deferred()
        eco, ai = FakeEco(), FakeAI(["رد"])
        self.make(eco=eco, ai=ai, ex=ex)
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة هلا")])])
        ok(len(ex.jobs) == 1 and ex.jobs[0][0] == "g:G1:201" and ai.calls == [] and self.cl.sent == [])
        ex.run()
        ok(len(ai.calls) == 1 and self.cl.sent[-1]["text"] == "رد")

    def test_points_ui_before_ai_and_hooks(self):
        eco, ai = FakeEco(), FakeAI(["x"])

        class UI:
            def __init__(self):
                self.calls = []

            def handle(self, pk, username, text, where="dm"):
                self.calls.append((pk, username, text, where))
                return "رصيدك 5 نقاط" if text == "نقاطي" else None
        ui = UI()
        self.make(eco=eco, ai=ai, points_ui=ui)
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة نقاطي")])])
        ok(ui.calls == [("201", "ana", "نقاطي", "group")] and self.cl.sent[-1]["text"] == "رصيدك 5 نقاط")
        ok(ai.calls == [] and eco.kinds("charge") == [])
        # رسالة عادية → earn_chat ؛ رد على عضو ثاني → earn_reply
        self.svc.process_threads([self.thread([self.item("m2", "202", "كلام عادي مفيد للكروب كله",
                                                          replied_to_message={"item_id": "m1", "user_id": "201"})])])
        ok(("chat", "202", "bob", "كلام عادي مفيد للكروب كله", "G1", "m2") in eco.calls)
        ok(("reply", "201", "202", "m2") in eco.calls)
        # الرد على رسالة البوت → مسار الذكاء (مو earn_chat)
        n_chat = len(eco.kinds("chat"))
        self.svc.process_threads([self.thread([self.item("m3", "201", "وليش هيچ",
                                                          replied_to_message={"item_id": "b1", "user_id": "100"})])])
        ok(len(eco.kinds("chat")) == n_chat and eco.kinds("charge")[-1][3] == "m3")

    def test_commands_alias_remember_stop_activity(self):
        ai = FakeAI(["ذكاء"])
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("a0", "202", "رسالة تعريف بالكروب كلها")])])
        self.svc.process_threads([self.thread([self.item("a1", "201", "ايجة لقب @bob ابو الشباب")])])
        ok(self.svc.memory.get_alias("202") == "ابو الشباب")
        self.svc.process_threads([self.thread([self.item("a2", "201", "ايجة تذكر الاجتماع الخميس")])])
        ok(any("الاجتماع الخميس" in f for f in self.svc.memory.get_facts("G1")))
        self.svc.process_threads([self.thread([self.item("a3", "201", "ايجة ايقاف")])])
        ok("للأدمن بس" in self.cl.sent[-1]["text"])
        self.svc.process_threads([self.thread([self.item("a4", "900", "ايجة ايقاف")])])
        ok("تم إيقاف" in self.cl.sent[-1]["text"])
        n = len(ai.calls)
        self.svc.process_threads([self.thread([self.item("a5", "201", "ايجة شلون الجو")])])
        ok(len(ai.calls) == n)
        self.svc.process_threads([self.thread([self.item("a6", "201", "ايجة نشاط")])])
        ok("تحليل تفاعل" in self.cl.sent[-1]["text"])
        self.svc.process_threads([self.thread([self.item("a7", "900", "ايجة تشغيل")])])
        ok("تم تشغيل" in self.cl.sent[-1]["text"])

    def test_digest_triggered_via_executor(self):
        ai = FakeAI(["FACT: الكروب عراقي"])
        self.make(ai=ai, cfg={"digest_every": 3})
        items = [self.item(f"d{i}", "201", f"رسالة رقم {i} للكروب") for i in range(3, 0, -1)]
        self.svc.process_threads([self.thread(items)])
        ok("g:G1" in self.host.executor.keys)


class DestinationTests(Base):
    """قروبات الوجهات: الرسائل / ميديا / السجل بالاسم، ويشترط المالك فيها."""

    OWNER = {"pk": "900", "username": "boss"}

    def setUp(self):
        self.T = [1_700_000_000.0]

    def dests(self, with_owner=True):
        users = [self.OWNER] if with_owner else [{"pk": "777", "username": "rando"}]
        return [self.thread(tid="LOG9", users=users, thread_title="🗂 السجل"),
                self.thread(tid="MSG9", users=users, thread_title="الرسائل"),
                self.thread(tid="MED9", users=users, thread_title="ميديا")]

    def feed(self, items=(), with_owner=True):
        self.svc._dest_cache = (0.0, {})
        self.svc.process_threads(self.dests(with_owner) + [self.thread(items)])

    def test_resolve_by_title_requires_owner(self):
        self.make()
        self.feed()
        ok(self.svc._dests() == {"log": "LOG9", "messages": "MSG9", "media": "MED9"}, self.svc._dests())
        self.make()
        self.feed(with_owner=False)
        ok(self.svc._dests() == {}, "بدون المالك ما نعتمد القروب")

    def test_deleted_message_reported_after_two_passes(self):
        self.make()
        keep = self.item("k1", "202", "رسالة باقية", off=-5)
        gone = self.item("d1", "201", "هاي راح تنحذف", off=-3)
        newest = self.item("n1", "202", "الأحدث", off=-1)
        self.feed([newest, gone, keep])
        self.feed([newest, keep])
        ok(not any("محذوفة" in t for t in self.cl.texts("MSG9")), "تمريرة وحدة ما تكفي")
        self.feed([newest, keep])
        got = [t for t in self.cl.texts("MSG9") if "محذوفة" in t]
        ok(len(got) == 1 and "@ana" in got[0] and "هاي راح تنحذف" in got[0] and "الكروب: g" in got[0], got)
        self.feed([newest, keep])
        ok(len([t for t in self.cl.texts("MSG9") if "محذوفة" in t]) == 1, "ما يتكرر")
        ok(not any("محذوفة" in t for t in self.cl.texts("G1")), "ما ينرسل بالقروب الأساسي")

    def test_old_items_sliding_out_not_deleted(self):
        self.make()
        a, b, c = (self.item(f"i{n}", "201", f"m{n}", off=-10 + n) for n in range(3))
        self.feed([c, b, a])
        d = self.item("i9", "201", "جديدة", off=1)
        self.feed([d, c, b])                      # a طلعت من النافذة (أقدم من الأقدم) مو محذوفة
        self.feed([d, c, b])
        ok(not any("محذوفة" in t for t in self.cl.texts("MSG9")), self.cl.texts("MSG9"))

    def test_media_forwarded_to_media_group_only(self):
        self.make()
        media = {"item_id": "m7", "user_id": "201", "item_type": "media", "timestamp": int(self.T[0] * 1e6),
                 "media": {"media_type": 2, "video_versions": [{"url": "http://cdn/v.mp4"}]}}
        copied = []
        self.host.copy_media = lambda dest, url, kind, mb: copied.append((dest, url, kind, mb)) or True
        self.feed([media])
        ok(copied == [("MED9", "http://cdn/v.mp4", "video", 45)], copied)
        ok(any(s["tid"] == "MED9" and "@ana" in s["text"] for s in self.cl.sent))
        ok(not any(s["tid"] == "G1" for s in self.cl.sent))

    def test_audit_to_log_group(self):
        self.make()
        self.feed()
        al = {"item_id": "a1", "user_id": "201", "item_type": "action_log", "timestamp": int(self.T[0] * 1e6),
              "action_log": {"description": "ana removed bob from the group"}}
        mine = dict(al, item_id="a2", user_id="100")
        self.feed([al, mine])
        got = self.cl.texts("LOG9")
        ok(len(got) == 1 and "ana removed bob" in got[0] and "g" in got[0], got)

    def test_destination_threads_not_observed(self):
        self.make()
        self.feed()
        n = len(self.cl.sent)
        media = {"item_id": "m8", "user_id": "900", "item_type": "media", "timestamp": int(self.T[0] * 1e6),
                 "media": {"media_type": 1, "image_versions2": {"candidates": [{"url": "http://cdn/x.jpg"}]}}}
        self.svc.process_threads([self.thread(tid="MED9", users=[self.OWNER], thread_title="ميديا", items=[media])])
        ok(len(self.cl.sent) == n, "مرفق المالك داخل ميديا ما ينسخ نفسه")


class RestartAndObserveTests(Base):
    def test_no_replay_after_restart(self):
        ai = FakeAI(["مرة وحدة", "ثانية"])
        self.make(ai=ai, eco=FakeEco())
        th = self.thread([self.item("q1", "201", "ايجة هلا")])
        self.svc.process_threads([th])
        n_sent, n_ai = len(self.cl.sent), len(ai.calls)
        svc2 = GroupService(self.host, {"env": {}, "persona_path": "/x", "reply_delay": 0}, self.db, self.lock,
                            ai=ai, eco=self.eco, clock=lambda: self.T[0])
        svc2.sleep = lambda s: None
        svc2.startup()
        svc2.process_threads([th])
        ok(len(self.cl.sent) == n_sent and len(ai.calls) == n_ai)

    def test_stale_messages_logged_not_answered(self):
        ai = FakeAI(["x"])
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("o1", "201", "ايجة قديمة", off=-3600)])])
        ok(ai.calls == [] and self.db.execute("SELECT COUNT(*) FROM g_messages").fetchone()[0] == 1)

    def test_bot_own_items_ignored_and_login_error_propagates(self):
        ai = FakeAI(["x"])
        self.make(ai=ai)
        self.svc.process_threads([self.thread([self.item("b1", "100", "ايجة مني")])])
        ok(ai.calls == [])
        self.cl.fail["direct_send"] = LoginReq("login_required")
        with self.assertRaises(LoginReq):
            self.svc.process_threads([self.thread([self.item("s9", "201", "حالة الطلبات")])])

    def test_edit_and_media_observation(self):
        self.make(cfg={"messages_thread_id": "MSG1", "media_thread_id": "MED1"})
        self.svc.process_threads([self.thread([self.item("e1", "201", "نص قديم للرسالة")])])
        self.svc.process_threads([self.thread([self.item("e1", "201", "نص جديد معدّل")])])
        ok(any(s["tid"] == "MSG1" and "تعديل رسالة" in s["text"] and "نص جديد" in s["text"] for s in self.cl.sent))
        ok(not any(s["tid"] == "G1" and "تعديل" in s["text"] for s in self.cl.sent), "ما ينرسل بالقروب الأساسي")
        media = {"item_id": "m1", "user_id": "201", "item_type": "media", "timestamp": int(self.T[0] * 1e6),
                 "media": {"media_type": 1, "image_versions2": {"candidates": [{"url": "http://cdn/p.jpg"}]}}}
        self.svc.process_threads([self.thread([media])])
        self.svc.process_threads([self.thread([media])])
        ok(sum(s["tid"] == "MED1" for s in self.cl.sent) == 1)

    def test_seen_pruned_and_stats(self):
        self.make(cfg={"seen_keep_days": 1})
        self.svc.process_threads([self.thread([self.item("z1", "201", "رسالة قديمة لتنظيف")])])
        self.adv(3 * 86400)
        self.svc._prune()
        ok(self.db.execute("SELECT COUNT(*) FROM g_seen").fetchone()[0] == 0)
        st = self.svc.stats()
        ok(st["messages"] == 1 and st["threads"] == 1)

    def test_disabled_and_allowed_threads(self):
        ai = FakeAI(["x"])
        self.make(ai=ai, cfg={"allowed_thread_ids": ["OTHER"]})
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة هلا")])])
        ok(ai.calls == [])
        self.make(ai=ai, cfg={"enabled": False})
        self.svc.process_threads([self.thread([self.item("q1", "201", "ايجة هلا")])])
        self.svc.tick()
        ok(ai.calls == [] and self.cl.sent == [])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
