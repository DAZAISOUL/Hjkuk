# -*- coding: utf-8 -*-
"""قروبات السجل/الرسائل/الميديا: وقت مفصّل بتوقيت العراق (12 ساعة) + فيديو/صورة بدون خربطة + بدون تكرار،
والسرعة: طلبات الشبكة الدورية ما توقف خيط الفحص، وتأخير الطلبات الافتراضي صغير."""
import logging
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
import dm_core  # noqa: E402
from igcommon import KeyedExecutor, fmt_dt  # noqa: E402

CHECKS = [0]
UTC = __import__("datetime").timezone.utc
TS = __import__("datetime").datetime


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def epoch(y, mo, d, h, mi, s):
    return TS(y, mo, d, h, mi, s, tzinfo=UTC).timestamp()


class Format(unittest.TestCase):
    def test_iraq_12h_full_detail(self):
        ok(fmt_dt(epoch(2026, 12, 14, 2, 50, 12)) == "الاثنين 14 كانون الأول 2026 — 5:50:12 ص", fmt_dt(epoch(2026, 12, 14, 2, 50, 12)))
        ok(fmt_dt(epoch(2026, 12, 14, 12, 5, 9)) == "الاثنين 14 كانون الأول 2026 — 3:05:09 م")
        ok(fmt_dt(epoch(2026, 12, 13, 21, 0, 0)).endswith("— 12:00:00 ص"), "منتصف الليل 12 ص")
        ok(fmt_dt(epoch(2026, 12, 14, 9, 0, 0)).endswith("— 12:00:00 م"), "الظهر 12 م")
        ok(fmt_dt(epoch(2026, 7, 1, 10, 30, 0), seconds=False) == "الأربعاء 1 تموز 2026 — 1:30 م")
        ok(fmt_dt(epoch(2026, 1, 1, 0, 0, 0), tz_offset=0).endswith("12:00:00 ص"), "tz قابل للتغيير")
        months = ("كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
                  "تشرين الأول", "تشرين الثاني", "كانون الأول")
        for m, name in enumerate(months, 1):
            ok(f" 1 {name} 2026 — " in fmt_dt(epoch(2026, m, 1, 12, 0, 0)), (m, name))
        for h in range(24):                                  # ما فيه ولا ساعة بنظام 24 (13..23)
            s = fmt_dt(epoch(2026, 5, 5, h, 7, 7), tz_offset=0)
            ok(not re.search(r"— (1[3-9]|2[0-3]):", s) and re.search(r"— \d{1,2}:07:07 [صم]$", s), s)


class LogBase(tg.Base):
    OWNER = {"pk": "900", "username": "boss"}

    def setUp(self):
        self.T = [1_700_000_000.0]                           # الأربعاء 15 تشرين الثاني 2023 — 1:13:20 ص بغداد

    def feed(self, items=()):
        self.svc._dest_cache = (0.0, {})
        users = [self.OWNER]
        self.svc.process_threads([self.thread(tid="LOG9", users=users, thread_title="🗂 السجل"),
                                  self.thread(tid="MSG9", users=users, thread_title="الرسائل"),
                                  self.thread(tid="MED9", users=users, thread_title="ميديا"),
                                  self.thread(items)])

    def photo(self, iid, off=0, **kw):
        d = {"item_id": iid, "user_id": "201", "item_type": "media", "timestamp": int((self.T[0] + off) * 1e6),
             "media": {"media_type": 1, "image_versions2": {"candidates": [{"url": "http://cdn/p.jpg", "width": 1080}]}}}
        d.update(kw)
        return d

    def video(self, iid, off=0, **kw):
        d = {"item_id": iid, "user_id": "201", "item_type": "media", "timestamp": int((self.T[0] + off) * 1e6),
             "media": {"media_type": 2, "image_versions2": {"candidates": [{"url": "http://cdn/vthumb.jpg", "width": 640}]},
                       "video_versions": [{"url": "http://cdn/v_small.mp4", "width": 360, "height": 640},
                                          {"url": "http://cdn/v_big.mp4", "width": 720, "height": 1280}]}}
        d.update(kw)
        return d


class Times(LogBase):
    def test_deleted_message_has_sent_and_detected_times_12h(self):
        self.make()
        gone = self.item("d1", "201", "راح تنحذف", off=-3)
        keep = self.item("k1", "202", "باقية", off=-5)
        newest = self.item("n1", "202", "الأحدث", off=-1)
        self.feed([newest, gone, keep])
        self.adv(14 * 3600)                                   # العصر: لازم تطلع «م» مو 15:13
        for _ in range(3):
            self.feed([newest, keep])
        got = [t for t in self.cl.texts("MSG9") if "محذوفة" in t]
        ok(len(got) == 1, got)
        t = got[0]
        ok("🕐 أُرسلت: الأربعاء 15 تشرين الثاني 2023 — 1:13:17 ص" in t, t)
        ok("🗑 انحذفت (اكتُشف الحذف): الأربعاء 15 تشرين الثاني 2023 — 3:13:20 م (بتوقيت العراق)" in t, t)
        ok("15:13" not in t, "بدون نظام 24")

    def test_audit_log_has_event_time(self):
        self.make()
        self.feed()
        act = {"item_id": "a1", "user_id": "201", "item_type": "action_log", "timestamp": int(self.T[0] * 1e6),
               "action_log": {"description": "ana removed bob from the group"}}
        self.adv(30)
        self.feed([act])
        got = [t for t in self.cl.texts("LOG9") if "removed bob" in t]
        ok(len(got) == 1 and "🕐 الأربعاء 15 تشرين الثاني 2023 — 1:13:20 ص (بتوقيت العراق)" in got[0], got)
        self.svc._audit("⛔ اختبار")
        last = self.cl.texts("LOG9")[-1]
        ok("— 1:13:50 ص (بتوقيت العراق)" in last, last)                      # الوقت الحالي إذا ما انعطى وقت حدث

    def test_edit_notice_times(self):
        self.make()
        first = self.item("e1", "201", "نص أول", off=-2)
        self.feed([first])
        self.adv(3600)
        self.feed([dict(first, text="نص معدّل")])
        got = [t for t in self.cl.texts("MSG9") if "تعديل" in t]
        ok(len(got) == 1 and "أُرسلت: الأربعاء 15 تشرين الثاني 2023 — 1:13:18 ص" in got[0]
           and "عُدّلت: الأربعاء 15 تشرين الثاني 2023 — 2:13:20 ص" in got[0], got)


class MediaKinds(LogBase):
    def setUp(self):
        super().setUp()
        self.copied = []

    def make(self, *a, **kw):
        svc = super().make(*a, **kw)
        self.host.copy_media = lambda dest, url, kind, mb: self.copied.append((kind, url)) or True
        return svc

    def captions(self):
        return [s["text"] for s in self.cl.sent if s["tid"] == "MED9"]

    def test_video_then_photo_not_mixed_and_best_quality(self):
        self.make()
        self.feed([self.photo("p1", off=-1), self.video("v1", off=-2)])
        ok(sorted(self.copied) == [("photo", "http://cdn/p.jpg"), ("video", "http://cdn/v_big.mp4")], self.copied)
        caps = self.captions()
        v = [c for c in caps if "🎬 فيديو" in c]
        p = [c for c in caps if "🖼 صورة" in c]
        ok(len(caps) == 2 and len(v) == 1 and len(p) == 1 and "معاينة" not in v[0] and "صورته المصغّرة" not in v[0], caps)
        ok("🕐 أُرسل: الأربعاء 15 تشرين الثاني 2023 — 1:13:18 ص (بتوقيت العراق)" in v[0], v[0])
        ok("🕐 أُرسل: الأربعاء 15 تشرين الثاني 2023 — 1:13:19 ص (بتوقيت العراق)" in p[0], p[0])

    def test_video_without_url_in_inbox_is_resolved_from_thread(self):
        self.make()
        thumb_only = self.video("v2")
        del thumb_only["media"]["video_versions"]              # الإنبوكس ما رجّع رابط الفيديو
        ok(self.svc._media_target(thumb_only)[0] == "photo" and self.svc._is_video_item(thumb_only))
        self.svc._get_raw_items = lambda tid, limit=100: [self.video("other"), self.video("v2")]
        self.feed([thumb_only])
        ok(self.copied == [("video", "http://cdn/v_big.mp4")], self.copied)
        ok("🎬 فيديو" in self.captions()[0] and "صورته المصغّرة" not in self.captions()[0], self.captions())

    def test_video_unresolvable_is_labelled_not_passed_as_photo(self):
        self.make()
        thumb_only = self.video("v3")
        del thumb_only["media"]["video_versions"]
        self.svc._get_raw_items = lambda tid, limit=100: []
        self.feed([thumb_only])
        ok(self.copied == [("photo", "http://cdn/vthumb.jpg")], self.copied)
        cap = self.captions()[0]
        ok("🎬 فيديو (انلقت صورته المصغّرة بس" in cap and "🖼 صورة" not in cap, cap)

    def test_same_item_never_forwarded_twice(self):
        self.make()
        p = self.photo("dup1")
        self.feed([p])
        self.svc._forward_media("G1", "photo", "http://cdn/p.jpg", "", "x", p, [])
        self.feed([self.item("n", "202", "ثانية", off=2), p])
        ok(self.copied == [("photo", "http://cdn/p.jpg")], self.copied)

    def test_deleted_attachment_times_and_label(self):
        self.make()
        keep = self.item("k1", "202", "باقية", off=-9)
        newest = self.item("n1", "202", "الأحدث", off=-1)
        v = self.video("vx", off=-5)
        self.svc._seen.add("vx")                               # انشاف قبل (ما نسخناه): حذفه يرسل المرفق
        self.feed([newest, v, keep])
        for _ in range(3):
            self.feed([newest, keep])
        cap = [c for c in self.captions() if "مرفق محذوف" in c]
        ok(len(cap) == 1 and "🎬 فيديو" in cap[0] and "🗑 اكتُشف الحذف:" in cap[0] and "🕐 أُرسل:" in cap[0], self.captions())


class BackgroundFetch(LogBase):
    def test_tick_does_not_wait_for_network_and_applies_next_tick(self):
        ex = KeyedExecutor(2)
        self.make(ex=ex)
        self.cl.requests.setdefault(self.tid, {})["300"] = "newbie"
        self.svc.process_threads([self.thread()])
        orig, calls, fetch_threads = self.svc._participant_requests, [], []

        def slow(tid):
            calls.append(tid)
            fetch_threads.append(threading.current_thread().name)
            time.sleep(0.6)
            return orig(tid)
        self.svc._participant_requests = slow
        t0 = time.perf_counter()
        self.svc.tick()
        dt = time.perf_counter() - t0
        ok(dt < 0.3, f"tick انتظر الشبكة {dt:.2f}s")
        ok(not self.svc.polls, "النتيجة لسا ما انطبقت")
        ex.wait_idle(5)
        ok(calls == ["G1"] and fetch_threads[0] != threading.current_thread().name, (calls, fetch_threads))
        self.svc.tick()                                        # الدورة الجاية تطبّق النتيجة بخيط الفحص
        ok(f"{self.tid}_300" in self.svc.polls, self.svc.polls)
        ok(self.svc._participant_requests is slow and len(calls) == 1, "ما انعاد الجلب قبل موعده")
        ex.shutdown()

    def test_fetch_not_stacked_while_previous_still_running(self):
        ex = KeyedExecutor(2)
        self.make(ex=ex)
        self.svc.process_threads([self.thread()])
        gate, calls = threading.Event(), []
        self.svc._participant_requests = lambda tid: calls.append(tid) or gate.wait(2) or {}
        ok(self.svc._bg_kick("req", self.svc._fetch_requests) is True)
        ok(self.svc._bg_kick("req", self.svc._fetch_requests) is False, "ثاني بنفس الوقت مرفوض")
        gate.set()
        ex.wait_idle(5)
        ok(self.svc._bg_kick("req", self.svc._fetch_requests) is True, "بعد ما خلص ينفع")
        ex.wait_idle(5)
        ex.shutdown()

    def test_fatal_error_in_background_reaches_tick(self):
        ex = KeyedExecutor(2)
        self.make(ex=ex)
        self.svc.process_threads([self.thread()])
        self.cl.fail["participant_requests"] = tg.Throttled("429")
        with self.assertRaises(tg.Throttled):                  # الجلب بالخلفية، والخطأ ينعاد بخيط الفحص (قد يصير بنفس الدورة أو اللي بعدها)
            for _ in range(3):
                self.svc.tick()
                ex.wait_idle(5)
        ex.shutdown()

    def test_pending_and_spam_scan_processed_on_poll_thread(self):
        ex = KeyedExecutor(2)
        self.make(ex=ex)
        seen = {}
        real_raw = self.svc._raw
        self.svc._raw = lambda ep, **kw: (seen.setdefault("fetch", threading.current_thread().name),
                                          {"inbox": {"threads": [self.thread(tid="PEND1", users=[{"pk": "777", "username": "x"}])]}})[1] \
            if ep == "direct_v2/pending_inbox/" else {"inbox": {"threads": []}}
        orig_pt = self.svc.process_threads

        def pt(threads, is_pending=False):
            if is_pending:
                seen["apply"] = threading.current_thread().name
            return orig_pt(threads, is_pending=is_pending)
        self.svc.process_threads = pt
        self.svc.tick()
        ex.wait_idle(5)
        self.svc.tick()
        ok(seen.get("fetch") and seen.get("apply") == threading.current_thread().name
           and seen["fetch"] != seen["apply"], seen)
        ok("PEND1" in self.svc.threads, "الكروب المعلّق انعالج")
        self.svc._raw = real_raw
        ex.shutdown()


class DmLoop(unittest.TestCase):
    def bot(self):
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        b.cfg["pending_every"] = 1
        b.housekeeping = lambda: None
        return b

    def test_pending_inbox_in_background_when_async(self):
        b = self.bot()
        ex = KeyedExecutor(2)
        b.heavy = ex
        calls = []

        def fetch(pending=False):
            calls.append(pending)
            if pending:
                time.sleep(0.6)
                return [{"thread_id": "P1", "items": [], "users": []}]
            return []
        b.fetch_threads = fetch
        t0 = time.perf_counter()
        b.poll_once()
        dt = time.perf_counter() - t0
        ok(dt < 0.3, f"الدورة انتظرت طلب الـ pending: {dt:.2f}s")
        ex.wait_idle(5)
        ok(calls == [False, True], calls)
        got = []
        orig_take = b._pending_take
        b._pending_take = lambda: got.append(orig_take()) or got[-1]
        b.poll_once()
        ok(got and got[0] and got[0][0]["thread_id"] == "P1", got)
        ex.shutdown()

    def test_pending_inline_same_cycle_and_errors(self):
        b = self.bot()
        calls = []
        b.fetch_threads = lambda pending=False: calls.append(pending) or ([] if not pending else [{"thread_id": "P", "items": []}])
        b.poll_once()
        ok(calls == [False, True] and b._pend_ready is None and b._pend_busy is False, (calls, b._pend_ready))

        def boom(pending=False):
            if pending:
                raise RuntimeError("network hiccup")
            return []
        b.fetch_threads = boom
        b.poll_once()                                          # خطأ عادي بالـpending ينبلع
        err = type("LoginRequired", (Exception,), {})
        b.fetch_threads = lambda pending=False: (_ for _ in ()).throw(err("login_required")) if pending else []
        with self.assertRaises(err):                           # خطأ الجلسة يوصل لحلقة الفحص (relogin)
            b.poll_once()

    def test_slow_cycle_is_logged_once_per_window(self):
        b = self.bot()
        b.fetch_threads = lambda pending=False: (time.sleep(0.05), [])[1]
        b.cfg["slow_cycle_seconds"] = 0.01
        with self.assertLogs(dm_core.log, level="WARNING") as cm:
            b.poll_once()
            b.poll_once()
        warns = [m for m in cm.output if "دورة فحص بطيئة" in m]
        ok(len(warns) == 1 and "جلب الإنبوكس" in warns[0], cm.output)
        b2 = self.bot()
        b2.fetch_threads = lambda pending=False: (time.sleep(0.02), [])[1]
        b2.cfg["slow_cycle_seconds"] = 0
        with self.assertNoLogs(dm_core.log, level="WARNING"):
            b2.poll_once()
        ok(True)

    def test_save_state_only_when_changed(self):
        b = self.bot()
        with tempfile.TemporaryDirectory() as d:
            old = dm_core.STATE_PATH
            dm_core.STATE_PATH = Path(d) / "state.json"
            try:
                b.watermark = 5
                b.save_state()
                ok(dm_core.STATE_PATH.exists())
                dm_core.STATE_PATH.unlink()
                b.save_state()
                ok(not dm_core.STATE_PATH.exists(), "ما تغيّر شي: ما يكتب")
                b.watermark = 6
                b.save_state()
                ok(dm_core.STATE_PATH.exists() and '"watermark": 6' in dm_core.STATE_PATH.read_text("utf-8"))
            finally:
                dm_core.STATE_PATH = old


class Delay(unittest.TestCase):
    def test_parse_delay(self):
        p = dm_core.parse_delay
        ok(p([0.1, 0.4]) == [0.1, 0.4] and p([0.4, 0.1]) == [0.1, 0.4] and p("0.3") == [0.3, 0.3] and p(2) == [2.0, 2.0])
        ok(p(0) is None and p([0, 0]) is None and p(None) is None and p("") is None, "0/فاضي = بدون تأخير")
        ok(p("abc", (0.5, 1.5)) == [0.5, 1.5] and p(["x", 1], (0.1, 0.4)) == [0.1, 0.4] and p([1], (0.1, 0.4)) == [0.1, 0.4])

    def test_defaults_are_small_and_old_fixed_delay_gone(self):
        d = dm_core.DEFAULTS
        ok(max(d["ig_delay"]) <= 0.5 and max(d["media_delay"]) <= 2, "التأخير الافتراضي صغير")
        src = open(os.path.join(ROOT, "dm_core.py"), encoding="utf-8").read()
        ok("delay_range = [1, 3]" not in src, "التأخير الثابت القديم 1–3ث انشال")
        ok('make_client(cfg, role="media")' in open(os.path.join(ROOT, "igbot.py"), encoding="utf-8").read())


if __name__ == "__main__":
    logging.disable(logging.NOTSET)
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
