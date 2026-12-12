# -*- coding: utf-8 -*-
"""اختبار المسارات: النقاط والأوامر السريعة ما تنتظر خلف تحميل، والرفع بعميل مستقل، والفحص التكيّفي."""
import sqlite3
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

ig = types.ModuleType("instagrapi"); ig.config = types.ModuleType("instagrapi.config")
sys.modules.setdefault("instagrapi", ig); sys.modules.setdefault("instagrapi.config", ig.config)
sys.modules.setdefault("yt_dlp", types.ModuleType("yt_dlp"))

import dm_core  # noqa: E402
import igbot  # noqa: E402
from test_group_service import FakeClient  # noqa: E402

OK = 0
FAILS = []


def check(cond, msg=""):
    global OK
    if cond:
        OK += 1
    else:
        FAILS.append(msg)
        print("FAIL:", msg)


TMP = Path(tempfile.mkdtemp(prefix="iglane_"))
dm_core.TMP_DIR = TMP / "tmp"
dm_core.STATE_PATH = TMP / "state.json"
SLEEPS = []
dm_core.time.sleep = lambda s: SLEEPS.append(s)
dm_core.head_size = lambda u: 1_000_000

GATE = threading.Event()          # يحجب التحميل لين نفتحه
DL_STARTED = threading.Event()


def blocking_download(url, dest, max_bytes):
    DL_STARTED.set()
    GATE.wait(10)
    Path(dest).write_bytes(b"\0" * 2048)
    return str(dest)


dm_core.download_file = blocking_download

MEDIA = {"items": [{"media_type": 2, "user": {"username": "someone", "is_private": False},
                    "caption": {"text": "hi"}, "video_duration": 12,
                    "video_versions": [{"width": 720, "height": 1280, "url": "http://cdn/720.mp4"},
                                       {"width": 1080, "height": 1920, "url": "http://cdn/1080.mp4"},
                                       {"width": 480, "height": 854, "url": "http://cdn/480.mp4"}]}]}


class IG(FakeClient):
    user_id = "100"
    username = "olibot"

    def __init__(self):
        super().__init__()
        self.inbox, self.dm, self.videos, self.cards = [], [], [], []
        self.owner_followers, self.follow_bot = set(), set()

    def private_request(self, endpoint, data=None, params=None, with_signature=True):
        if endpoint == "direct_v2/inbox/":
            return {"inbox": {"threads": self.inbox}}
        if endpoint.endswith("/usernameinfo/"):
            return {"user": {"pk": "900", "username": endpoint.split("/")[1]}}
        if endpoint.startswith("users/") and endpoint.endswith("/info/"):
            pk = endpoint.split("/")[1]
            return {"user": {"username": {"900": "v6il9v", "100": "olibot"}.get(pk, "u" + pk)}}
        if endpoint.startswith("friendships/show/"):
            return {"followed_by": endpoint.split("/")[2] in self.follow_bot}
        if endpoint.startswith("friendships/900/followers/"):
            return {"users": [{"pk": p} for p in self.owner_followers]}
        if endpoint.startswith("media/"):
            return MEDIA
        return super().private_request(endpoint, data=data, params=params, with_signature=with_signature)

    def direct_answer(self, tid, text):
        self.dm.append((str(tid), text))

    def direct_send_video(self, path, thread_ids=None, **kw):
        (self.cards if Path(path).name.startswith('card_') else self.videos).append((Path(path).name, thread_ids))
        return SimpleNamespace(id="v")

    direct_send_photo = direct_send_video


CTR = [0]


def now_us():
    CTR[0] += 1
    return int(time.time() * 1e6) + CTR[0]


def make(media=None):
    cl = IG()
    cfg = dict(dm_core.DEFAULTS)
    cfg.update({"sessionid": "x", "follow_username": "v6il9v", "mode": "both",
                "groups": {"persona_path": "/nonexistent", "reply_delay": 0, "env": {}}})
    db = sqlite3.connect(":memory:", check_same_thread=False)
    bot = igbot.build(cl, cfg, db=db, env={}, inline=False, media_cl=media)
    if bot.groups:
        bot.groups.sleep = lambda s: None
    dm_core.STATE_PATH.unlink(missing_ok=True)
    bot.startup()
    cl.owner_followers.add("201"); cl.follow_bot.add("201")
    return bot, cl


def say(bot, cl, text, uid="201", uname="ali"):
    cl.inbox = [{"thread_id": "7" + uid, "is_group": False, "users": [{"pk": uid, "username": uname}],
                 "items": [{"item_id": "i%d" % now_us(), "user_id": uid, "timestamp": now_us(),
                            "item_type": "text", "text": text}]}]
    bot.rate.clear()
    bot.poll_once()


def settle(bot, t=10):
    """السريع يسلّم للثقيل: ننتظر السريع، بعدين الثقيل، بعدين السريع مرة ثانية."""
    return bot.executor.wait_idle(t) and bot.heavy.wait_idle(t) and bot.executor.wait_idle(t)


def texts(cl):
    return [t for _, t in list(cl.dm)]


# ───────────── 1) النقاط ما تنتظر خلف تحميل (نفس المستخدم) + الرفع بعميل مستقل
print("▶ مسار النقاط منفصل عن التحميل")
media = IG()
bot, cl = make(media=media)
check(bot.heavy is not bot.executor, "المسار الثقيل منفصل عن السريع")

say(bot, cl, "https://www.instagram.com/reel/CxYz12AbCde/")
settle(bot, 5)
check(any("الجودة" in t for t in texts(cl)), "قائمة الجودة وصلت")
say(bot, cl, "2")
check(DL_STARTED.wait(5), "التحميل بدأ")
check(bot.heavy.busy("h:201"), "التحميل شغّال بالمسار الثقيل (محجوب)")

mark = len(cl.dm)
t0 = time.time()
say(bot, cl, "نقاطي")
check(bot.executor.wait_idle(3), "المسار السريع فاضي")
reply = [t for _, t in cl.dm[mark:]]
check(any("مستواك" in t for t in reply), "ردّ النقاط وصل والتحميل لسا محجوب: %r" % (reply,))
check(time.time() - t0 < 2.0, "ردّ النقاط سريع (%.2fs)" % (time.time() - t0))
check(not GATE.is_set() and bot.heavy.busy("h:201"), "التحميل لسا ما خلص وقت ردّ النقاط")

GATE.set()
check(settle(bot, 10), "التحميل خلص بعد الفتح")
check(len(media.videos) == 1 and len(cl.videos) == 0, "الرفع مرّ بعميل الرفع المستقل (%s/%s)" % (len(media.videos), len(cl.videos)))

# ───────────── 2) بدون عميل رفع: يرجع للعميل الأساسي
print("▶ بدون عميل رفع مستقل")
bot2, cl2 = make(media=None)
say(bot2, cl2, "https://www.instagram.com/reel/CxYz12AbCde/")
settle(bot2, 5)
say(bot2, cl2, "2")
settle(bot2, 10)
check(len(cl2.videos) == 1, "الرفع بالعميل الأساسي لما ما فيه عميل مستقل")

# ───────────── 3) فحص تكيّفي
print("▶ سرعة الفحص")
bot.last_activity = time.time()
active = [bot.poll_delay() for _ in range(50)]
check(all(0.7 <= d <= 0.9 for d in active), "وقت النشاط 0.7–0.9s: %.2f..%.2f" % (min(active), max(active)))
bot.last_activity = time.time() - 3600
idle = [bot.poll_delay() for _ in range(50)]
check(all(3.0 <= d <= 3.8 for d in idle), "وقت الخمول 3–3.8s: %.2f..%.2f" % (min(idle), max(idle)))
check(max(idle) < 4 and max(active) < 1, "أسرع بكثير من القديم (6 + 0..2)")

bot.last_activity = 0
before = bot.last_activity
say(bot, cl, "مساعدة")
check(bot.last_activity > before, "رسالة جديدة ترجّعه لوضع السرعة")

# ───────────── 4) الإرسال: بدون انتظار بعد آخر رسالة
print("▶ إرسال بدون تأخير زايد")
SLEEPS.clear()
bot.send_text("7201", "رسالة قصيرة")
check(SLEEPS == [], "ما فيه نوم بعد آخر (أو وحيد) جزء: %r" % (SLEEPS,))
SLEEPS.clear()
bot.send_text("7201", "كلمة " * 200)           # أكثر من جزء
check(len(SLEEPS) >= 1 and all(0.3 <= s <= 0.7 for s in SLEEPS), "نوم قصير بين الأجزاء فقط: %r" % (SLEEPS,))

for ex in (bot.executor, bot.heavy, bot2.executor, bot2.heavy):
    ex.shutdown()
print(f"{OK} checks passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
