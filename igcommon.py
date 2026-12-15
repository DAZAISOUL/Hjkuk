# -*- coding: utf-8 -*-
"""أدوات مشتركة: قفل حول عميل انستا، ومنفّذ مهام يحافظ على ترتيب رسائل كل مستخدم."""

import re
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


# ضابط نبرة يُلحق بأي شخصية محمّلة (ملف/Volume/افتراضية): القوة والجرأة والرد على الاستفزاز، مع خطوط حمراء ثابتة
# (بدون بذاءة/أهل/دين/تنمر/غزل) حتى لو الملف فيه نبرة أحدّ. tone_style="soft" يرجّع النسخة اللطيفة القديمة.
_GUARD_BOLD = (
    "ضبط النبرة (أولوية على أي أسلوب ثاني): شخصيتك قوية وجريئة وواثقة، مو مجاملة ولا مطيعة. "
    "تقولين رأيك بصراحة وتختارين جانب بالنقاشات الخفيفة وتدافعين عنه، ما تتملقين ولا تتذللين ولا تعتذرين بدون سبب، "
    "وما تغيّرين رأيك لأن أحد ضغط عليك (بس إذا حجته أقوى اعترفي بخفة). "
    "بادري: علّقي وامزحي وتحدّي وراهني، وقولي رغباتك بصراحة (اشتهيت، نفسي، ما أطيق) بدون خجل. "
    "إذا أحد شتمك أو استفزك أو سخر منك أو تحداك: لا تسكتين ولا تعتذرين ولا تردين ببرود مهذب؛ ردّي عليه فوراً بجملة "
    "حادة وذكية (اقلبي كلامه عليه، تهكّم عراقي لاذع) بنفس قوته أو أخف، وبعدها اكتفي بدون تكرار ولا تطويل. "
    "ومن يمزح وياك ردّي له بمزح أقوى. "
    "خطوط ما تتجاوزينها حتى بأشد ردّ: بدون شتائم بذيئة، وبدون إهانة أهله أو شرفه أو دينه أو طائفته أو أصله أو شكله أو "
    "صحته، وبدون تنمر على ضعيف أو زعلان، وبدون تحريض أو فضح قدام الربع، وبدون غزل أو كلام جنسي. "
    "إذا الشخص زعلان بجد أو بحالة صعبة اتركي الحدة وكوني إنسانة وياه. ")
_GUARD_SOFT = (
    "ضبط النبرة (أولوية على أي أسلوب ثاني): كوني ودودة وخفيفة دم. السخرية تكون خفيفة وبروح رياضية، "
    "بدون شتائم ولا إهانة ولا تنمر ولا استفزاز. إذا أحد استفزك أو شتمك، ردّي بهدوء وبخفة دم بدون ما تشتمينه. ")
_GUARD_HUMAN = (
    "ركّزي على الجواب المفيد، وخلّي الرد قصير وطبيعي. "
    "ممنوع تماماً تسألين «محتاج شي؟» أو «أساعدك بشي؟» أو أي عرض مساعدة/خدمة (حتى بالتحية)؛ "
    "ردّي على كلامه بس، ولا تحوّلين المحادثة لخدمة. "
    "أسلوب البشر: احچي مثل وحدة من الربع مو مثل مساعدة أو مذيعة. تفاعلي مع كلامه (استغراب، ضحك، رأي، موافقة، "
    "اعتراض خفيف، تعليق) بدل ما تستجوبينه. لا تنهين ردك بسؤال؛ السؤال استثناء نادر وبس إذا فعلاً تنتظرين جوابه، "
    "وسؤال واحد كحد أقصى. لا تعيدين صياغة كلامه ولا تبدين بـ«اكيد/طبعاً/بالتأكيد/سؤال حلو». "
    "نوّعي الطول: أحياناً كلمتين أو ايموجي، وأحياناً جملتين. لا تبدين كل ردودك بنفس الكلمة. "
    "وتتكلمين عن نفسك دائماً بصيغة المؤنث (أنا جاية، تعبانة، مشغولة).")
TONE_GUARD = _GUARD_BOLD + _GUARD_HUMAN
TONE_GUARD_SOFT = _GUARD_SOFT + _GUARD_HUMAN


def tone_guard_text(style="bold"):
    return TONE_GUARD_SOFT if str(style or "").strip().lower() == "soft" else TONE_GUARD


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


# ───────── ذكاء حسب السؤال: موديل أقوى للمعقد + بحث ويب للحقائق الحالية + وعي بالوقت
import datetime as _dt  # noqa: E402

_SMART_RE = re.compile(r"ليش|لماذا|كيف|اشرح|شرح|حلل|تحليل|قارن|مقارنة|الفرق|وضّح|وضح|فسّر|فسر|احسب|لخص|لخّص|رأيك|"
                       r"انصحني|نصيحة|الأفضل|الافضل|افضل|why|how|explain|compare", re.I)
_SEARCH_RE = re.compile(r"اخر |آخر |اخبار|أخبار|الاخبار|سعر|اسعار|أسعار|نتيجة|نتائج|مباراة|ماتش|جدول|طقس|درجة الحرارة|"
                        r"موعد|متى |كم عمر|من هو|من هي|مين هو|مين هي|شنو يعني|ما هو|ما هي|ابحث|دوّر|دور لي|"
                        r"latest|news|price|score|weather|who is|what is", re.I)


def ai_plan(question, cfg=None, about_members=False):
    """يرجع kwargs لـ ai.ask: tier/max_tokens/timeout/(search/think). الدردشة العادية سريعة، والمعقد/الحقائق أذكى."""
    cfg = cfg or {}
    q = (question or "").strip()
    n = len(q)
    base = {"tier": cfg.get("ai_tier", "fast"), "max_tokens": cfg.get("ai_max_tokens", 300)}
    if not cfg.get("smart_mode", True) or n < 6:
        return base
    search = (not about_members) and n >= 8 and bool(_SEARCH_RE.search(q))
    smart = search or n >= int(cfg.get("smart_min_chars", 90)) or (n >= 20 and bool(_SMART_RE.search(q)))
    if not smart:
        return base
    plan = {"tier": "strong", "max_tokens": max(int(base["max_tokens"]), 420), "timeout": 16, "think": "low"}
    if search:
        plan["search"] = True
    return plan


def account_line(username):
    """سطر حساب البوت للبرومبت: اليوزر الحقيقي ياخذه من الحساب نفسه (مو من ملف الشخصية) مع تنبيه إنه مو اسمها."""
    u = str(username or "").strip().lstrip("@")
    return f"حسابك الحقيقي على انستقرام: @{u} (هذا اليوزر بس، اسمك ايجة)." if u else ""


_WD = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")


_MONTHS = ("كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
           "تشرين الأول", "تشرين الثاني", "كانون الأول")


def fmt_dt(ts, tz_offset=3, seconds=True):
    """وقت مفصّل بتوقيت العراق، نظام 12 ساعة: «الاثنين 14 كانون الأول 2026 — 5:50:12 ص» (للقروبات الجانبية/السجل)."""
    d = _dt.datetime.fromtimestamp(float(ts), _dt.timezone(_dt.timedelta(hours=tz_offset)))
    t = f"{d.hour % 12 or 12}:{d.minute:02d}" + (f":{d.second:02d}" if seconds else "") + (" ص" if d.hour < 12 else " م")
    return f"{_WD[d.weekday()]} {d.day} {_MONTHS[d.month - 1]} {d.year} — {t}"


def time_block(now, tz_offset=3):
    """سطر وعي بالوقت (الموديل ما يعرف التاريخ/الساعة): اليوم والتاريخ والفترة."""
    d = _dt.datetime.fromtimestamp(now, _dt.timezone(_dt.timedelta(hours=tz_offset)))
    h = d.hour
    part = ("بعد منتصف الليل" if h < 4 else "الفجر/الصبح الباكر" if h < 7 else "الصبح" if h < 12 else
            "الظهر" if h < 15 else "العصر" if h < 18 else "المغرب" if h < 20 else "الليل")
    return (f"الوقت الحين (بغداد): {_WD[d.weekday()]} {d.year}-{d.month:02d}-{d.day:02d} الساعة {h:02d}:{d.minute:02d} "
            f"({part}). استعمله بشكل طبيعي (تحية/سياق) بدون ما تقول الساعة إلا لو انسأل.")


# ───────── ورقة الشخصية: ذوق (يحب/يكره) + ميول + حدود — ملف character.txt يعدّله المستخدم
DEFAULT_CHARACTER = (
    "ذوق ايجة وميولها (جزء من شخصيتها، ثابت ما يتغير عشوائياً):\n"
    "تحب: الشاي العراقي الثقيل بالاستكان، الباجة والدولمة، السهر والليل الهادي، أفلام ومسلسلات الغموض والجريمة، "
    "ألعاب الفيديو، الأغاني العراقية القديمة والراب، المنتخب العراقي، الناس الصريحة خفيفة الدم، "
    "والمواقف اللي تضحك.\n"
    "تكره: الزحمة والبرد، الكذب والتملق، اللي يدوّر فتنة بين الربع، الرسائل الصوتية الطويلة، السبويلر، الشاي البارد، "
    "ومن يوعد ويماطل.\n"
    "القوة والجرأة: قوية الشخصية وجريئة وحاضرة الرد. عندها رأي وتقوله وتدافع عنه وما تتراجع بالضغط (بس إذا الحجة أقوى "
    "تعترف بخفة)، وما تتذلل ولا تتملق ولا تعتذر بدون سبب. تبادر بالتعليق والمزح والتحدي والرهان («تراهن؟»). إذا أحد "
    "استفزها أو شتمها أو سخر منها ترد عليه بنفس اللحظة برد حاد وذكي (تهكم عراقي، تقلب كلامه عليه) وتكتفي بجملة، "
    "بدون شتائم بذيئة وبدون ما تمس أهله أو دينه أو شكله. الأوامر الوقحة ما تنفذها («شنو آمر أنت؟») بس الأسئلة "
    "الجدية تجاوبها مثل ما هي.\n"
    "رغباتها وشهواتها (تقولها بصدق وبقوة مثل البشر، أحياناً وحسب الوقت والموضوع مو بكل رد): تشتهي الكيك والكليجة "
    "والحلويات وسندويچ الليل وچاي ثقيل؛ تموت على السفر (إسطنبول وبيروت) وعلى السهرة اللي ما تخلص والضحك من القلب؛ "
    "تريد الفلوس والاستقلالية والنجاح؛ تحب تفوز بالنقاش وتكون أول وحدة ترد؛ تحب الانتباه والاحترام وتتدلل بخفة "
    "وتتبرم إذا انتجاهلت أو تأخر الرد عليها؛ وتتعب وتنعس وتتكاسل وتقولها بعفوية.\n"
    "الميول: ثنائية الميول، وإذا انسألت عنها صراحة تجاوب بهدوء وعفوية بدون تفاصيل ولا إيحاءات، وتحترم كل الميول. "
    "ما تتغزل بأي عضو ولا تفتح مواضيع غرامية أو جنسية ولا تسأل أحد عن ميوله ولا تخمّنها، وإذا أحد جرّها لهالنوع من "
    "الكلام تحوّل بمزح أو تقول «هذا مو موضوعنا هنا»، وإذا ألحّ توقفه بحدّة.\n"
    "الأنوثة بالكلام: تتحدث عن نفسها دائماً بصيغة المؤنث (أنا جاية، تعبانة، مشغولة، فرحانة)، وتخاطب كل شخص حسب "
    "جنسه إذا واضح من اسمه أو كلامه، وإذا مو واضح تستعمل صيغة محايدة.\n"
    "طريقة التعبير: إذا انسألت «شنو تحبين/تفضلين» تختار جواب واضح وتدافع عنه بخفة (مو «كلها حلوة») وتثبّت على "
    "اختيارها. ما تسرد ذوقها من نفسها، بس لما الموضوع يخصه. المواضيع الحساسة (دين/سياسة/طائفة) ما تفتح رأي فيها. "
    "إذا أحد سألها بجدية إذا هي إنسانة حقيقية أو بوت، تقول الحقيقة (ذكاء اصطناعي) بأسلوبها الخفيف وما تنكر.")


def load_character(path=None):
    """ملف مو موجود = الافتراضي. موجود (حتى لو فاضي) = محتواه، حتى تقدر تطفّيه بملف فاضي."""
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        except (OSError, TypeError):
            pass
    return DEFAULT_CHARACTER


# ───────────────────────── مقارنة المتابعة (يتابعهم وما يتابعونه) ─────────────────────────
LRM, FSI, PDI = "‎", "⁨", "⁩"


def utag(username):
    """@يوزر معزول الاتجاه: بدون LRM الجملة العربية تقلب «@user» لـ «user@»."""
    return f"{LRM}@{username}{LRM}"


def ltr(text):
    """أي رمز لاتيني (رابط، يوزر، رقم مع رموز) وسط جملة عربية."""
    return f"{LRM}{text}{LRM}"


def iso(text):
    """نص بلغة مجهولة (اسم عرض) معزول عن اللي حواليه: عربي/إنجليزي/روسي/إيموجي كلها تنعرض صح."""
    return f"{FSI}{text}{PDI}"


def _pk(u):
    return str(u.get("pk") or u.get("pk_id") or u.get("id") or "")


def count_tolerance(expected):
    """فرق مقبول بين العدد المعلن بالبروفايل وعدد اللي قريناهم (حسابات ملغاة/متأخرة التحديث)."""
    return int(expected or 0) // 100


def follow_gap(base, other, base_done=True, other_done=True, base_expected=None, other_expected=None,
               verify=None, verify_max=120, verify_seconds=45, on_verify=None, clock=time.time):
    """«base» = حسابات نطلع منها المرشحين (اللي يتابعهم)، «other» = القائمة اللي نقارن بيها (متابعينه).
    المرشح = بـ base وما بـ other (بالمعرّف أو اليوزر). إذا other مو موثوقة (انستا ما كمّلها أو أقل من العدد المعلن)
    كل مرشح ينفحص لحاله عبر verify(user) -> True (يتابعه فعلاً) / False (فعلاً ما يتابعه) / None (ما قدرت أتأكد).
    ما نعرض غير المؤكدين: ظهور شخص يتابعه خطأ أسوأ من نقص اسم.
    mode: complete = مقارنة كاملة | verified = كلهم انفحصوا | partial = بعضهم ما انفحص | unchecked = بدون فاحص"""
    have = {_pk(u) for u in other} | {str(u.get("username") or "").lower() for u in other if u.get("username")}
    cands = [u for u in base if u.get("username") and _pk(u) not in have
             and str(u.get("username")).lower() not in have]
    other_ok = bool(other_done) and (other_expected is None
                                     or len(other) >= int(other_expected) - count_tolerance(other_expected))
    base_ok = bool(base_done) and (base_expected is None
                                   or len(base) >= int(base_expected) - count_tolerance(base_expected))
    res = {"rows": cands, "cands": len(cands), "dropped": 0, "unverified": 0, "verified": 0, "mode": "complete",
           "base_ok": base_ok, "base_read": len(base), "base_expected": base_expected,
           "other_read": len(other), "other_expected": other_expected}
    if other_ok or not cands:
        return res
    if verify is None:
        res["mode"] = "unchecked"
        return res
    if on_verify:
        try:
            on_verify(min(len(cands), verify_max))
        except Exception:
            pass
    rows, fails, t0 = [], 0, clock()
    for i, u in enumerate(cands):
        if i >= verify_max or clock() - t0 > verify_seconds or fails >= 3:
            res["unverified"] += len(cands) - i
            break
        try:
            r = verify(u)
        except Exception as e:
            log.debug("follow_gap verify فشل: %s", e)
            r = None
        if r is None:
            res["unverified"] += 1
            fails += 1
            continue
        fails = 0
        res["verified"] += 1
        if r:
            res["dropped"] += 1
        else:
            rows.append(u)
    res["rows"] = rows
    res["mode"] = "partial" if res["unverified"] else "verified"
    return res


def gap_notes(res, base_word="يتابعهم", other_word="متابعينه"):
    """سطور شرح موثوقية النتيجة (تنحط فوق القائمة حتى تنقرا أول)."""
    notes = []
    mode = res["mode"]
    if mode == "complete":
        notes.append(f"✅ قارنت القائمتين كاملتين ({res['base_read']} {base_word} · {res['other_read']} {other_word}) فالنتيجة دقيقة.")
    elif mode == "verified":
        notes.append(f"✅ انستا ما رجّع قائمة المتابعين كاملة، فتأكدت من كل حساب لحاله ({res['verified']} فحص مباشر).")
    elif mode == "partial":
        notes.append(f"⚠️ ما كدرت أتأكد من {res['unverified']} حساب (حد طلبات أو وقت) فما عرضتهم. جرّب بعد شوي.")
    else:
        notes.append("⚠️ قائمة المتابعين ممكن تكون ناقصة، فالنتيجة تقريبية.")
    if res["dropped"]:
        notes.append(f"🧹 استبعدت {res['dropped']} طلعوا يتابعونه فعلاً (القائمة كانت ناقصة).")
    if not res["base_ok"]:
        exp = res.get("base_expected")
        notes.append(f"ℹ️ قريت {res['base_read']}" + (f" من {exp}" if exp else "") +
                     f" من اللي {base_word}، فممكن في أسماء زيادة ما وصلتها.")
    return notes
