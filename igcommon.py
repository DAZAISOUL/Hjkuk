# -*- coding: utf-8 -*-
"""أدوات مشتركة: قفل حول عميل انستا، ومنفّذ مهام يحافظ على ترتيب رسائل كل مستخدم."""

import hashlib
import logging
import random
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("igbot")


class LockedClient:
    """يغلّف كائن instagrapi.Client: كل استدعاء دالة يمر بقفل واحد (المكتبة مو آمنة للخيوط).
    الخصائص العادية (user_id, uuid, ...) تمر مباشرة."""

    def __init__(self, cl, lock=None):
        object.__setattr__(self, "_cl", cl)
        object.__setattr__(self, "_lock", lock or threading.RLock())

    @property
    def raw(self):
        return self._cl

    def __getattr__(self, name):
        attr = getattr(self._cl, name)
        if not callable(attr):
            return attr
        lock = self._lock

        def locked(*a, **kw):
            with lock:
                return attr(*a, **kw)
        locked.__name__ = getattr(attr, "__name__", name)
        return locked

    def __setattr__(self, name, value):
        setattr(self._cl, name, value)


class VarDict(dict):
    """قاموس رسائل: إذا القيمة قائمة/tuple يرجع واحدة عشوائية كل مرة (تنويع الردود الجاهزة)."""

    def __getitem__(self, key):
        v = super().__getitem__(key)
        return random.choice(v) if isinstance(v, (list, tuple)) else v

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def variants(self, key):
        v = super().__getitem__(key)
        return list(v) if isinstance(v, (list, tuple)) else [v]


# ضابط نبرة يُلحق بأي شخصية محمّلة (ملف/Volume/افتراضية): يمنع الشتم والتنمر حتى لو الملف فيه نبرة حادة.
TONE_GUARD = ("ضبط النبرة (أولوية على أي أسلوب ثاني): كن ودوداً وخفيف دم. السخرية تكون خفيفة وبروح رياضية، "
              "بدون شتائم ولا إهانة ولا تنمر ولا استفزاز. إذا أحد استفزك أو شتمك، رد بهدوء وبخفة دم بدون ما تشتمه. "
              "ركّز على الجواب المفيد، واجعل الرد قصير وطبيعي. "
              "ممنوع تماماً تسأل «محتاج شي؟» أو «أساعدك بشي؟» أو أي عرض مساعدة/خدمة (حتى بالتحية)؛ "
              "رد على كلامه بس، ولا تحوّل المحادثة لخدمة. "
              "أسلوب البشر: احچي مثل واحد من الربع مو مثل مساعد أو مذيع. تفاعل مع كلامه (استغراب، ضحك، رأي، موافقة، "
              "اعتراض خفيف، تعليق) بدل ما تستجوبه. لا تنهي ردك بسؤال؛ السؤال استثناء نادر وبس إذا فعلاً تنتظر جوابه، "
              "وسؤال واحد كحد أقصى. لا تعيد صياغة كلامه ولا تبدي بـ«اكيد/طبعاً/بالتأكيد/سؤال حلو». "
              "نوّع الطول: أحياناً كلمتين أو ايموجي، وأحياناً جملتين. لا تبدي كل ردودك بنفس الكلمة.")


class Dedup:
    """يمنع تكرار نفس النص حرفياً (انستا يعتبره سبام): أول مرة يرسل كما هو، والتكرار ياخذ ذيل مختلف.
    يراقب نفس المحادثة (15 دقيقة) وكل المحادثات (نفس النص أكثر من مرتين خلال دقيقتين)."""

    TAILS = (" 👌", " ✅", " ✨", " 🔹", " ⚡", " 💬", " 🔸", " 🙂", " 👍", " 🫡")

    def __init__(self, thread_window=900, global_window=120, global_limit=2, clock=time.time, enabled=True):
        self.thread_window, self.global_window, self.global_limit = thread_window, global_window, global_limit
        self.clock, self.enabled = clock, enabled
        self._t, self._g = {}, {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(text):
        return hashlib.md5(" ".join(str(text).split()).encode("utf-8")).hexdigest()[:16]

    def vary(self, thread_id, text):
        if not self.enabled or not text:
            return text
        k, tid, now = self._key(text), str(thread_id), self.clock()
        with self._lock:
            tq = self._t.setdefault((tid, k), deque())
            gq = self._g.setdefault(k, deque())
            while tq and now - tq[0] > self.thread_window:
                tq.popleft()
            while gq and now - gq[0] > self.global_window:
                gq.popleft()
            n = max(len(tq), len(gq) - self.global_limit + 1 if len(gq) >= self.global_limit else 0)
            tq.append(now)
            gq.append(now)
            if len(self._t) > 2000:
                for key in [x for x, q in self._t.items() if not q or now - q[-1] > self.thread_window][:1000]:
                    self._t.pop(key, None)
                for key in [x for x, q in self._g.items() if not q or now - q[-1] > self.global_window][:1000]:
                    self._g.pop(key, None)
        return text if n <= 0 else text + self.TAILS[(n - 1) % len(self.TAILS)]


class InlineExecutor:
    """ينفّذ فوراً بنفس الخيط (للاختبارات ووضع بدون خيوط)."""

    def submit(self, key, fn, *a, **kw):
        try:
            fn(*a, **kw)
        except Exception:
            log.exception("مهمة فشلت (%s)", key)

    def wait_idle(self, timeout=None):
        return True

    def shutdown(self):
        pass


class KeyedExecutor:
    """مهام نفس المفتاح تنفذ بالتسلسل (ترتيب رسائل المستخدم)، ومفاتيح مختلفة تنفذ بالتوازي."""

    def __init__(self, workers=4):
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="igw")
        self.lock = threading.Lock()
        self.queues = {}
        self.cv = threading.Condition(self.lock)
        self.active = 0

    def submit(self, key, fn, *a, **kw):
        with self.lock:
            q = self.queues.get(key)
            if q is not None:
                q.append((fn, a, kw))
                return
            self.queues[key] = deque([(fn, a, kw)])
            self.active += 1
        self.pool.submit(self._drain, key)

    def _drain(self, key):
        while True:
            with self.lock:
                q = self.queues.get(key)
                if not q:
                    self.queues.pop(key, None)
                    self.active -= 1
                    self.cv.notify_all()
                    return
                fn, a, kw = q.popleft()
            try:
                fn(*a, **kw)
            except Exception:
                log.exception("مهمة فشلت (%s)", key)

    def busy(self, key):
        with self.lock:
            return key in self.queues

    def wait_idle(self, timeout=10.0):
        with self.cv:
            return self.cv.wait_for(lambda: self.active == 0, timeout)

    def shutdown(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
