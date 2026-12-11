# -*- coding: utf-8 -*-
"""أدوات مشتركة: قفل حول عميل انستا، ومنفّذ مهام يحافظ على ترتيب رسائل كل مستخدم."""

import logging
import threading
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
