# -*- coding: utf-8 -*-
"""اختبار تكامل: تحميل + نقاط + كروبات بنفس البوت (عميل انستا مزيّف)."""
import os
import sqlite3
import sys
import tempfile
import time
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

# instagrapi / yt_dlp مزيّفة
ig = types.ModuleType("instagrapi"); ig.config = types.ModuleType("instagrapi.config")
sys.modules.setdefault("instagrapi", ig); sys.modules.setdefault("instagrapi.config", ig.config)
sys.modules.setdefault("yt_dlp", types.ModuleType("yt_dlp"))

import dm_core  # noqa: E402
import igbot  # noqa: E402
from igcommon import KeyedExecutor  # noqa: E402
from test_group_service import FakeClient, FakeAI  # noqa: E402

OK = 0
FAILS = []


def check(cond, msg=""):
    global OK
    if cond:
        OK += 1
    else:
        FAILS.append(msg)
        print("FAIL:", msg)


TMP = Path(tempfile.mkdtemp(prefix="igint_"))
dm_core.TMP_DIR = TMP / "tmp"
dm_core.STATE_PATH = TMP / "state.json"
dm_core.time.sleep = lambda s: None
dm_core.head_size = lambda u: 1_000_000
DOWNLOAD_FAIL = [False]


def fake_download(url, dest, max_bytes):
    if DOWNLOAD_FAIL[0]:
        raise RuntimeError("404 cdn")
    Path(dest).write_bytes(b"\0" * 2048)
    return str(dest)


dm_core.download_file = fake_download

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
        self.owner_followers = set()
        self.follow_bot = set()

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


def make(mode="both", cfg_extra=None, inline=True):
    cl = IG()
    cfg = dict(dm_core.DEFAULTS)
    cfg.update({"sessionid": "x", "follow_username": "v6il9v", "mode": mode,
                "groups": {"persona_path": "/nonexistent", "reply_delay": 0, "env": {}}})
    cfg.update(cfg_extra or {})
    db = sqlite3.connect(":memory:", check_same_thread=False)
    bot = igbot.build(cl, cfg, db=db, env={}, inline=inline)
    if bot.groups:
        bot.groups.sleep = lambda s: None
    dm_core.STATE_PATH.unlink(missing_ok=True)
    bot.startup()
    return bot, cl


def join(cl, *uids):
    for u in uids:
        cl.owner_followers.add(u); cl.follow_bot.add(u)


def say(bot, cl, uid, uname, text):
    mark = len(cl.dm)
    cl.inbox = [{"thread_id": "7" + uid, "is_group": False, "users": [{"pk": uid, "username": uname}],
                 "items": [{"item_id": "i%d" % now_us(), "user_id": uid, "timestamp": now_us(),
                            "item_type": "text", "text": text}]}]
    bot.rate.clear()
    bot.poll_once()
    return [t for tid, t in cl.dm[mark:] if tid == "7" + uid]


def joined(msgs):
    return "\n".join(msgs)


def main():
    bot, cl = make()
    check(bot.target_pk == "900" and bot.eco.is_free("900"), "owner pk resolved and free")
    check(bot.ui.owner_pk == "900", "ui owner")
    eco = bot.eco

    # غير متابع: يرفض ولا يعطي نقاط
    out = say(bot, cl, "201", "ali", "نقاطي")
    check("لازم تتابع" in joined(out), "gate blocks")
    check(eco.account("201") is None or eco.balance("201") == 0, "no welcome before follow")
    bot.follow_cache.clear()
    join(cl, "201", "202")

    # ترحيب + رصيد
    out = say(bot, cl, "201", "ali", "نقاطي")
    check("100 نقطة" in joined(out), "welcome + balance " + joined(out)[:80])
    check(eco.balance("201") == 100, "balance 100")

    # تحميل: قائمة بأسعار، اختيار 720 (HD = 16)
    out = say(bot, cl, "201", "ali", "https://www.instagram.com/reel/CxYz12AbCde/")
    menu = joined(out)
    check("1080p" in menu and "24💰" in menu and "16💰" in menu and "10💰" in menu, "menu prices: " + menu)
    out = say(bot, cl, "201", "ali", "2")
    check(len(cl.videos) == 1, "video sent")
    check(eco.balance("201") == 84 and "خُصم 16" in joined(out), "charged 16: %s %s" % (eco.balance("201"), joined(out)))

    # فشل تحميل → استرجاع
    DOWNLOAD_FAIL[0] = True
    say(bot, cl, "201", "ali", "https://www.instagram.com/reel/CxYz12AbCde/")
    out = say(bot, cl, "201", "ali", "1")
    DOWNLOAD_FAIL[0] = False
    check(eco.balance("201") == 84 and len(cl.videos) == 1, "refund on failed download %s" % eco.balance("201"))
    check(eco.ledger_ok(), "ledger ok after refund")

    # رصيد ما يكفي
    eco.admin_grant("201", -80)
    say(bot, cl, "201", "ali", "https://www.instagram.com/reel/CxYz12AbCde/")
    out = say(bot, cl, "201", "ali", "1")
    check("رصيدك ما يكفي" in joined(out) and len(cl.videos) == 1, "insufficient: " + joined(out)[:60])

    # يومي مرتين
    out = say(bot, cl, "201", "ali", "يومي")
    check("+30" in joined(out), "daily " + joined(out)[:50])
    out = say(bot, cl, "201", "ali", "يومي")
    check("استلمت راتبك اليوم" in joined(out), "daily twice")

    # ذكاء اصطناعي بالدايركت
    bot.ai = FakeAI(["بغداد"])
    eco.admin_grant("201", 100)
    b0 = eco.balance("201")
    out = say(bot, cl, "201", "ali", "اسأل شنو عاصمة العراق")
    check("بغداد" in joined(out) and eco.balance("201") == b0, "ai is free (no charge)")
    bot.ai = FakeAI([])
    b0 = eco.balance("201")
    out = say(bot, cl, "201", "ali", "اسأل سؤال ثاني")
    check(eco.balance("201") == b0 and any(v in joined(out) for v in dm_core.M.variants("ai_fail")), "ai failure: no charge, error shown")

    # أمر اوليفر + أمر نقاط بالدايركت
    out = say(bot, cl, "201", "ali", "اوليفر متجر")
    check("أسعار الخدمات" in joined(out), "oliver prefix to points")

    # معلومات انستا تنخصم عند النجاح فقط
    eco.admin_grant("201", 200)
    b0 = eco.balance("201")
    out = say(bot, cl, "201", "ali", "انستا someone")
    check(eco.balance("201") == b0 - 12 and "خُصم 12" in joined(out), "ig info charged 12: %s" % joined(out)[-80:])

    # المالك مجاني + أوامر المالك
    join(cl, "900")
    out = say(bot, cl, "900", "v6il9v", "اقتصاد")
    check("الاقتصاد" in joined(out), "owner dashboard")
    out = say(bot, cl, "201", "ali", "اقتصاد")
    check("الاقتصاد" not in joined(out), "non-owner no dashboard")

    # كروب: رسالة جودة تكسب، وأمر نقاط بالكروب
    eco.ensure("202", "bob")
    t_now = time.time()
    msg = {"item_id": "g1", "user_id": "202", "item_type": "text", "timestamp": int(time.time() * 1e6) + 1000,
           "text": "هذي رسالة طويلة وفيها كلام مفيد للنقاش بالكروب"}
    cl.inbox = [{"thread_id": "555", "is_group": True, "users": [{"pk": "202", "username": "bob"},
                                                                  {"pk": "201", "username": "ali"}],
                 "admin_user_ids": ["100"], "items": [msg], "thread_title": "g"}]
    b0 = eco.balance("202")
    bot.poll_once()
    check(eco.balance("202") == b0 + 2, "group chat earns 2 (%d->%d)" % (b0, eco.balance("202")))
    msg2 = dict(msg, item_id="g2", text="اوليفر نقاطي", timestamp=int(time.time() * 1e6) + 2000)
    cl.inbox[0]["items"] = [msg2]
    bot.poll_once()
    check(any("رصيدك" in s["text"] for s in cl.sent), "group points command answered")

    # تحدي + إشعار للخصم
    for p in ("201", "202"):
        eco.db.execute("UPDATE eco_accounts SET score=400 WHERE pk=?", (p,))
    say(bot, cl, "202", "bob", "نقاطي")                    # يسجّل خيط الدايركت لبوب
    out = say(bot, cl, "201", "ali", "تحدي @bob 50")
    check("أرسلت التحدي" in joined(out), "duel offered " + joined(out)[:60])
    mark = len(cl.dm)
    bot._tick_at = 0
    bot.housekeeping()
    check(any(tid == "7202" and "يتحداك" in t for tid, t in cl.dm[mark:]), "duel notice delivered")
    out = say(bot, cl, "202", "bob", "قبول تحدي")
    check("بدأ التحدي" in joined(out), "duel accepted")
    check(eco.ledger_ok(), "ledger ok at end")

    # وضع dm: بدون كروبات | وضع groups: الدايركت ما ينعالج
    b2, c2 = make(mode="dm")
    check(b2.groups is None, "mode dm no groups")
    b3, c3 = make(mode="groups")
    join(c3, "201")
    out = say(b3, c3, "201", "ali", "نقاطي")
    check(out == [], "mode groups ignores DMs")

    # نقاط مطفأة: التحميل يشتغل مجاناً
    b4, c4 = make(cfg_extra={"points": {"enabled": False}})
    check(b4.eco is None, "points disabled")
    join(c4, "201")
    say(b4, c4, "201", "ali", "https://www.instagram.com/reel/CxYz12AbCde/")
    say(b4, c4, "201", "ali", "2")
    check(len(c4.videos) == 1, "download works without points")

    # منفّذ خيوط: ترتيب نفس المفتاح محفوظ
    ex = KeyedExecutor(4)
    order = []
    for i in range(30):
        ex.submit("k", lambda i=i: (time.sleep(0.001), order.append(i)))
    for i in range(10):
        ex.submit("other%d" % i, lambda: None)
    check(ex.wait_idle(5) and order == list(range(30)), "keyed executor order")
    ex.shutdown()

    # بناء بخيوط حقيقية + رسالتين من مستخدمين مختلفين
    b5, c5 = make(inline=False)
    join(c5, "301", "302")
    c5.inbox = [{"thread_id": "7%d" % u, "is_group": False, "users": [{"pk": str(u), "username": "x%d" % u}],
                 "items": [{"item_id": "z%d" % u, "user_id": str(u), "timestamp": now_us(), "item_type": "text",
                            "text": "نقاطي"}]} for u in (301, 302)]
    b5.poll_once()
    check(b5.executor.wait_idle(5), "threaded idle")
    check(b5.eco.balance("301") == 100 and b5.eco.balance("302") == 100, "threaded welcome both")
    b5.executor.shutdown()

    print("%d checks passed, %d failed" % (OK, len(FAILS)))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
