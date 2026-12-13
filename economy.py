# -*- coding: utf-8 -*-
"""
محرّك النقاط (اقتصاد متوازن) — بدون اعتماد على انستا، يشتغل على SQLite مشترك.

الفكرة:
  • مصادر (تضخ نقاط): ترحيب، يومي + سلسلة أيام، رسائل جودة بالكروب، ردود، تصويت، مهام أسبوعية،
    جوائز المتصدرين، إحالات.
  • مصارف (تحرق نقاط): تحميل فيديو/ستوري/معلومات/قوائم، ذكاء اصطناعي، ضريبة الهدايا، رسوم التحدي، لقب مميز،
    وتآكل الأرصدة الضخمة.
  • مراقب يومي: يقارن (المُنتَج ÷ المحروق) بآخر 7 أيام ويضبط مضاعف الربح ومضاعف الأسعار والتآكل ليبقى الاثنين متساويين.
  • دفتر قيود لا يُعدَّل: مجموع قيود كل حساب = رصيده دائماً (فحص تلقائي بالاختبارات).
"""

import logging
import math
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

log = logging.getLogger("igbot.eco")

LEVEL_MAX = 100


def xp_for_level(level, k=12.0, power=1.6):
    """إجمالي نقاط التفاعل المطلوبة للوصول لمستوى معيّن (المستوى 1 = 0)."""
    return int(round(k * (max(1, min(LEVEL_MAX, int(level))) - 1) ** power))


# رتب حسب المستوى: (أول مستوى، الاسم، الايموجي)
LEVEL_RANKS = [(1, "مبتدئ", "🌱"), (10, "برونز", "🥉"), (20, "فضة", "🥈"), (35, "ذهب", "🥇"),
               (50, "بلاتين", "🔷"), (70, "ماسي", "💎"), (90, "أسطوري", "👑"), (100, "ملك الكروب", "🏆")]

ECO_DEFAULTS = {
    "enabled": True,
    "tz_offset": 10800,                 # بغداد UTC+3
    "free_pks": [],                     # معفيين من الدفع (المالك يضاف تلقائياً)
    "welcome": 0,                       # نظام مستويات: ما في رصيد ابتدائي
    "checkin_base": 30, "checkin_step": 5, "checkin_step_max": 9, "streak_week_bonus": 50,
    "chat_pts": 2, "chat_cap": 60, "chat_cooldown": 45, "chat_min_chars": 15, "chat_min_words": 4,
    "reply_pts": 2, "reply_cap": 20, "reply_pair_cap": 3,
    "vote_pts": 8, "vote_cap_n": 5, "vote_align_pts": 4,
    "prices": {
        "video_sd": 0, "video_hd": 0, "video_fhd": 0, "photo": 0, "story": 0,
        "ig_info": 0, "tt_info": 0, "list": 0, "ai_dm": 0, "ai_group": 0, "summary": 0,
    },
    "story_cap": 40,                    # أقصى سعر للستوريات بالطلب الواحد (قبل المضاعف)
    "gift_tax": 0.10, "gift_min": 10, "gift_daily_cap": 300, "gift_min_score": 250,
    "duel_fee": 0.10, "duel_min": 20, "duel_max": 500, "duel_hours": 24,
    "duel_offer_minutes": 15, "duel_min_score": 250, "duel_min_win_score": 30,
    "title_first": 250, "title_change": 80, "title_min_score": 1500, "title_max_len": 20,
    "hoard_cap": 10 ** 9,               # النقاط مستوى مو عملة: ما تتآكل
    "weekly_prizes": [200, 120, 80], "weekly_prize_min_score": 150,
    "quests": [
        {"id": "talker", "name": "متكلم الأسبوع", "kind": "chat", "need": 100, "reward": 60},
        {"id": "judge", "name": "قاضي الكروب", "kind": "vote", "need": 10, "reward": 50},
        {"id": "popular", "name": "محبوب الكروب", "kind": "reply", "need": 15, "reward": 40},
    ],
    "referral_referrer": 80, "referral_referee": 50, "referral_days": 3, "referral_month_cap": 5,
    "ranks": [[xp_for_level(lv), name, emoji, 0.0] for lv, name, emoji in LEVEL_RANKS],
    "ctl": {"window": 7, "k": 200, "band": 0.05, "gain": 0.6, "max_step": 0.06,
            "earn_min": 1.0, "earn_max": 1.0, "price_min": 0.8, "price_max": 1.6,
            "decay_max": 0.05, "decay_step": 0.004, "deny_hi": 0.30},
}

MINT_KINDS = {"welcome", "checkin", "streak", "chat", "reply", "vote", "vote_align", "quest", "prize",
              "referral", "admin_grant"}
SCORE_KINDS = MINT_KINDS - {"admin_grant"}


class EcoError(Exception):
    pass


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


# الوضع القديم (عملة: رصيد/أسعار/تآكل/سوق) — للاختبارات أو لو رجعت له: Economy(db, cfg=LEGACY_CURRENCY_CFG)
LEGACY_CURRENCY_CFG = {
    "welcome": 100, "hoard_cap": 1200,
    "prices": {"video_sd": 10, "video_hd": 16, "video_fhd": 24, "photo": 6, "story": 8, "ig_info": 12,
               "tt_info": 15, "list": 25, "summary": 25},
    "ranks": [[0, "برونز", "🥉", 0.00], [1500, "فضة", "🥈", 0.03], [6000, "ذهب", "🥇", 0.06],
              [18000, "ماسي", "💎", 0.10], [50000, "أسطوري", "👑", 0.15]],
    "ctl": {"earn_min": 0.6, "earn_max": 1.4},
    "quests": [{"id": "active", "name": "نشيط الأسبوع", "kind": "checkin", "need": 5, "reward": 60},
               {"id": "talker", "name": "متكلم الأسبوع", "kind": "chat", "need": 100, "reward": 60},
               {"id": "judge", "name": "قاضي الكروب", "kind": "vote", "need": 10, "reward": 50},
               {"id": "popular", "name": "محبوب الكروب", "kind": "reply", "need": 15, "reward": 40}],
}


class Economy:
    def __init__(self, db, lock=None, clock=time.time, cfg=None, owner_pks=()):
        self.db = db
        self.lock = lock or threading.RLock()
        self.clock = clock
        self.cfg = _merge(ECO_DEFAULTS, cfg)
        self.free = {str(x) for x in (self.cfg.get("free_pks") or []) if x} | {str(x) for x in owner_pks if x}
        self._last_tick_cache = None
        self._init_db()

    # ───────────────────────── قاعدة البيانات ─────────────────────────
    def _init_db(self):
        with self.lock, self.db:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS eco_accounts(
              pk TEXT PRIMARY KEY, username TEXT DEFAULT '', balance INTEGER DEFAULT 0,
              score INTEGER DEFAULT 0, earned INTEGER DEFAULT 0, spent INTEGER DEFAULT 0,
              streak INTEGER DEFAULT 0, best_streak INTEGER DEFAULT 0, last_checkin_day INTEGER DEFAULT -1,
              checkins INTEGER DEFAULT 0, created_day INTEGER DEFAULT 0, last_chat_ts REAL DEFAULT 0,
              title TEXT DEFAULT '', referrer TEXT DEFAULT '', season_wins INTEGER DEFAULT 0,
              welcomed INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS eco_ledger(
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, day INTEGER, week INTEGER, pk TEXT,
              kind TEXT, delta INTEGER, ref TEXT, score INTEGER DEFAULT 0, bal_after INTEGER);
            CREATE UNIQUE INDEX IF NOT EXISTS eco_ledger_ref ON eco_ledger(kind, ref) WHERE ref IS NOT NULL;
            CREATE INDEX IF NOT EXISTS eco_ledger_pk ON eco_ledger(pk, kind, day);
            CREATE INDEX IF NOT EXISTS eco_ledger_week ON eco_ledger(week, pk);
            CREATE TABLE IF NOT EXISTS eco_day(
              day INTEGER PRIMARY KEY, minted INTEGER DEFAULT 0, burned INTEGER DEFAULT 0,
              decayed INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0, denied INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS eco_params(k TEXT PRIMARY KEY, v REAL);
            CREATE TABLE IF NOT EXISTS eco_chat_seen(pk TEXT, h TEXT, ts REAL);
            CREATE INDEX IF NOT EXISTS eco_chat_seen_i ON eco_chat_seen(pk, h);
            CREATE TABLE IF NOT EXISTS eco_duels(
              id INTEGER PRIMARY KEY AUTOINCREMENT, a TEXT, b TEXT, stake INTEGER, state TEXT,
              created REAL, start REAL, end REAL, winner TEXT, a_score INTEGER, b_score INTEGER);
            CREATE TABLE IF NOT EXISTS eco_notices(
              id INTEGER PRIMARY KEY AUTOINCREMENT, pk TEXT, text TEXT, ts REAL);
            CREATE TABLE IF NOT EXISTS eco_seasons(
              season INTEGER, place INTEGER, pk TEXT, score INTEGER, PRIMARY KEY(season, place));
            """)

    # ───────────────────────── وقت ─────────────────────────
    def _day(self, ts=None):
        return int(((self.clock() if ts is None else ts) + self.cfg["tz_offset"]) // 86400)

    @staticmethod
    def week_of(day):
        return (day - 2) // 7          # الأسبوع يبدأ السبت

    @staticmethod
    def season_of(day):
        d = datetime.fromtimestamp(day * 86400, timezone.utc)
        return d.year * 100 + d.month

    # ───────────────────────── معاملات المراقب ─────────────────────────
    def _p(self, k, default=0.0):
        r = self.db.execute("SELECT v FROM eco_params WHERE k=?", (k,)).fetchone()
        return default if r is None else float(r[0])

    def _setp(self, k, v):
        self.db.execute("INSERT INTO eco_params(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                        (k, float(v)))

    @property
    def m_earn(self):
        with self.lock:
            return math.exp(self._p("le", 0.0))

    @property
    def m_price(self):
        with self.lock:
            return math.exp(self._p("lp", 0.0))

    @property
    def decay_rate(self):
        with self.lock:
            return self._p("decay", 0.0)

    # ───────────────────────── حسابات ─────────────────────────
    def _acct(self, pk, username=None):
        pk = str(pk)
        r = self.db.execute("SELECT pk FROM eco_accounts WHERE pk=?", (pk,)).fetchone()
        if r is None:
            self.db.execute("INSERT INTO eco_accounts(pk, username, created_day) VALUES(?,?,?)",
                            (pk, username or "", self._day()))
        elif username:
            self.db.execute("UPDATE eco_accounts SET username=? WHERE pk=? AND username<>?", (username, pk, username))
        return pk

    def ensure(self, pk, username=None):
        with self.lock, self.db:
            self._acct(pk, username)

    _COLS = ("pk", "username", "balance", "score", "earned", "spent", "streak", "best_streak",
             "last_checkin_day", "checkins", "created_day", "last_chat_ts", "title", "referrer",
             "season_wins", "welcomed")

    def account(self, pk):
        with self.lock:
            r = self.db.execute("SELECT %s FROM eco_accounts WHERE pk=?" % ",".join(self._COLS),
                                (str(pk),)).fetchone()
            if r is None:
                return None
            d = dict(zip(self._COLS, tuple(r)))
            d["rank"] = self.rank_of(d["score"])
            d["level"] = self.level_of(d["score"])
            d["week_score"] = self._score_sum(str(pk), week=self.week_of(self._day()))
            return d

    def balance(self, pk):
        with self.lock:
            r = self.db.execute("SELECT balance FROM eco_accounts WHERE pk=?", (str(pk),)).fetchone()
            return int(r[0]) if r else 0

    def is_free(self, pk):
        return str(pk) in self.free

    def add_free(self, pk):
        self.free.add(str(pk))

    def level_of(self, score):
        """المستوى 1..100 من مجموع نقاط التفاعل."""
        score = max(0, int(score))
        lv = 1
        while lv < LEVEL_MAX and score >= xp_for_level(lv + 1):
            lv += 1
        cur = xp_for_level(lv)
        if lv >= LEVEL_MAX:
            return {"level": lv, "max": True, "into": score - cur, "need": 0, "next_at": None, "progress": 1.0}
        nxt = xp_for_level(lv + 1)
        return {"level": lv, "max": False, "into": score - cur, "need": nxt - cur, "next_at": nxt,
                "progress": (score - cur) / max(1, nxt - cur)}

    def rank_of(self, score):
        ranks = self.cfg["ranks"]
        idx = 0
        for i, r in enumerate(ranks):
            if score >= r[0]:
                idx = i
        cur = ranks[idx]
        nxt = ranks[idx + 1] if idx + 1 < len(ranks) else None
        return {"index": idx, "name": cur[1], "emoji": cur[2], "discount": cur[3],
                "next_at": nxt[0] if nxt else None, "next_name": nxt[1] if nxt else None}

    def _score_sum(self, pk, week=None, season=None, since=None, until=None):
        q, a = "SELECT COALESCE(SUM(score),0) FROM eco_ledger WHERE pk=?", [pk]
        if week is not None:
            q += " AND week=?"; a.append(week)
        if season is not None:
            q += " AND day>=? AND day<?"; a += self._season_range(season)
        if since is not None:
            q += " AND ts>=?"; a.append(since)
        if until is not None:
            q += " AND ts<?"; a.append(until)
        return int(self.db.execute(q, a).fetchone()[0])

    def _season_range(self, season):
        y, m = divmod(season, 100)
        d0 = (datetime(y, m, 1, tzinfo=timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)).days
        y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
        d1 = (datetime(y2, m2, 1, tzinfo=timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)).days
        return [d0, d1]

    # ───────────────────────── القيد الأساسي ─────────────────────────
    def _day_add(self, day, **kw):
        self.db.execute("INSERT OR IGNORE INTO eco_day(day) VALUES(?)", (day,))
        for k, v in kw.items():
            self.db.execute("UPDATE eco_day SET %s=%s+? WHERE day=?" % (k, k), (int(v), day))

    def _post(self, pk, kind, delta, ref=None, score=0, flow=None):
        """يضيف قيد. يرجّع True إذا انطبق، False إذا مكرر (نفس kind+ref). flow: mint|burn|unburn|None"""
        delta = int(delta)
        pk = self._acct(pk)
        bal = int(self.db.execute("SELECT balance FROM eco_accounts WHERE pk=?", (pk,)).fetchone()[0])
        if bal + delta < 0:
            raise EcoError("insufficient")
        ts = self.clock()
        day = self._day(ts)
        try:
            self.db.execute(
                "INSERT INTO eco_ledger(ts,day,week,pk,kind,delta,ref,score,bal_after) VALUES(?,?,?,?,?,?,?,?,?)",
                (ts, day, self.week_of(day), pk, kind, delta, ref, int(score), bal + delta))
        except sqlite3.IntegrityError:
            return False
        earned = max(delta, 0) if kind in MINT_KINDS else 0
        spent = -delta if (delta < 0 and kind.startswith("spend:")) else 0
        self.db.execute("UPDATE eco_accounts SET balance=balance+?, score=score+?, earned=earned+?, spent=spent+? "
                        "WHERE pk=?", (delta, int(score), earned, spent, pk))
        if flow == "mint":
            self._day_add(day, minted=delta)
        elif flow == "burn":
            self._day_add(day, burned=-delta)
        elif flow == "unburn":
            self._day_add(day, burned=-delta)      # delta موجب: ننقص المحروق
        return True

    def _mint(self, pk, kind, amount, ref=None, score=None):
        amount = int(amount)
        if amount <= 0:
            return 0
        before = self._score_of(pk) if kind in SCORE_KINDS else None
        ok = self._post(pk, kind, amount, ref, score=amount if score is None else score, flow="mint") \
            if kind in SCORE_KINDS else self._post(pk, kind, amount, ref, score=0, flow="mint")
        if ok and before is not None:
            try:
                a, b = self.level_of(before), self.level_of(before + amount)
                if b["level"] > a["level"]:
                    rk = self.rank_of(before + amount)
                    self.notice(pk, f"🎉 مبروك! وصلت المستوى {b['level']} — {rk['emoji']} {rk['name']}")
            except Exception:
                pass
        return amount if ok else 0

    def _score_of(self, pk):
        r = self.db.execute("SELECT score FROM eco_accounts WHERE pk=?", (str(pk),)).fetchone()
        return int(r[0]) if r else 0

    def _count_today(self, pk, kind):
        r = self.db.execute("SELECT COALESCE(SUM(delta),0), COUNT(*) FROM eco_ledger WHERE pk=? AND kind=? AND day=?",
                            (pk, kind, self._day())).fetchone()
        return int(r[0]), int(r[1])

    def _amt(self, base):
        return max(1, int(round(base * self.m_earn)))

    def _cap(self, base):
        return max(1, int(round(base * self.m_earn)))

    def notice(self, pk, text):
        self.db.execute("INSERT INTO eco_notices(pk,text,ts) VALUES(?,?,?)", (str(pk), text, self.clock()))

    def pop_notices(self, limit=20):
        with self.lock, self.db:
            rows = self.db.execute("SELECT id,pk,text FROM eco_notices ORDER BY id LIMIT ?", (limit,)).fetchall()
            for r in rows:
                self.db.execute("DELETE FROM eco_notices WHERE id=?", (r[0],))
            return [(r[1], r[2]) for r in rows]

    # ───────────────────────── مصادر ─────────────────────────
    def grant_welcome(self, pk, username=None):
        if not self.cfg["enabled"]:
            return 0
        with self.lock, self.db:
            self._maybe_tick()
            self._acct(pk, username)
            n = self._mint(pk, "welcome", self.cfg["welcome"], ref="welcome:%s" % pk)
            if n:
                self.db.execute("UPDATE eco_accounts SET welcomed=1 WHERE pk=?", (str(pk),))
            return n

    def checkin(self, pk, username=None):
        """راتب يومي. يرجّع dict: ok, amount, streak, bonus, wait_s."""
        c = self.cfg
        with self.lock, self.db:
            self._maybe_tick()
            pk = self._acct(pk, username)
            today = self._day()
            a = self.db.execute("SELECT streak,last_checkin_day,best_streak,checkins,created_day FROM eco_accounts "
                                "WHERE pk=?", (pk,)).fetchone()
            streak, last, best, n, _cd = (int(x) for x in a)
            if last == today:
                nxt = (today + 1) * 86400 - c["tz_offset"]
                return {"ok": False, "amount": 0, "streak": streak, "bonus": 0,
                        "wait_s": max(0, int(nxt - self.clock()))}
            streak = streak + 1 if last == today - 1 else 1
            base = c["checkin_base"] + c["checkin_step"] * min(streak - 1, c["checkin_step_max"])
            amt = self._amt(base)
            got = self._post(pk, "checkin", amt, ref="checkin:%s:%d" % (pk, today), score=base, flow="mint")
            if not got:
                return {"ok": False, "amount": 0, "streak": streak, "bonus": 0, "wait_s": 0}
            bonus = 0
            if streak % 7 == 0:
                bonus = self._mint(pk, "streak", self._amt(c["streak_week_bonus"]),
                                   ref="streak:%s:%d" % (pk, today), score=c["streak_week_bonus"])
            self.db.execute("UPDATE eco_accounts SET streak=?, best_streak=?, last_checkin_day=?, checkins=checkins+1 "
                            "WHERE pk=?", (streak, max(best, streak), today, pk))
            self._after_checkin(pk)
            self._quests(pk)
            return {"ok": True, "amount": amt, "streak": streak, "bonus": bonus, "wait_s": 0}

    def _quality(self, t):
        if len(t) < self.cfg["chat_min_chars"] or len(t.split()) < self.cfg["chat_min_words"]:
            return False
        if len(set(t)) < 6 or re.search(r"https?://|www\.", t):
            return False
        return True

    def earn_chat(self, pk, username, text, thread_id, item_id):
        if not self.cfg["enabled"] or self.is_bot_cmd(text):
            return 0
        try:
            with self.lock, self.db:
                self._maybe_tick()
                pk = self._acct(pk, username)
                t = " ".join((text or "").split())
                if not self._quality(t):
                    return 0
                now = self.clock()
                last = float(self.db.execute("SELECT last_chat_ts FROM eco_accounts WHERE pk=?", (pk,)).fetchone()[0])
                if now - last < self.cfg["chat_cooldown"]:
                    return 0
                h = "%x" % (hash(t.lower()) & 0xFFFFFFFF)
                if self.db.execute("SELECT 1 FROM eco_chat_seen WHERE pk=? AND h=? AND ts>?",
                                   (pk, h, now - 86400)).fetchone():
                    return 0
                used, _n = self._count_today(pk, "chat")
                if used + self.cfg["chat_pts"] > self._cap(self.cfg["chat_cap"]):
                    return 0
                n = self._mint(pk, "chat", self.cfg["chat_pts"], ref="chat:%s" % item_id)
                if n:
                    self.db.execute("UPDATE eco_accounts SET last_chat_ts=? WHERE pk=?", (now, pk))
                    self.db.execute("INSERT INTO eco_chat_seen(pk,h,ts) VALUES(?,?,?)", (pk, h, now))
                    self.db.execute("DELETE FROM eco_chat_seen WHERE ts<?", (now - 2 * 86400,))
                    self._quests(pk)
                return n
        except Exception:
            log.exception("earn_chat")
            return 0

    @staticmethod
    def is_bot_cmd(text):
        t = (text or "").strip()
        return t.startswith((".", "/", "!")) or t.split(" ")[0] in ("ايجة", "ايجه", "إيجة", "إيجه", "اوليفر", "أوليفر")

    def earn_reply(self, author_pk, replier_pk, item_id):
        """النقاط تروح لصاحب الرسالة اللي انرد عليها (محبوبية)."""
        author_pk, replier_pk = str(author_pk), str(replier_pk)
        if not self.cfg["enabled"] or author_pk == replier_pk:
            return 0
        try:
            with self.lock, self.db:
                self._maybe_tick()
                self._acct(author_pk)
                used, _ = self._count_today(author_pk, "reply")
                if used + self.cfg["reply_pts"] > self._cap(self.cfg["reply_cap"]):
                    return 0
                pair = "reply-pair:%s>%s:%d" % (replier_pk, author_pk, self._day())
                cnt = int(self.db.execute("SELECT COUNT(*) FROM eco_ledger WHERE kind='reply_pair' AND ref LIKE ?",
                                          (pair + ":%",)).fetchone()[0])
                if cnt >= self.cfg["reply_pair_cap"]:
                    return 0
                n = self._mint(author_pk, "reply", self.cfg["reply_pts"], ref="reply:%s" % item_id)
                if n:
                    self._post(author_pk, "reply_pair", 0, ref="%s:%s" % (pair, item_id))
                    self._quests(author_pk)
                return n
        except Exception:
            log.exception("earn_reply")
            return 0

    def earn_vote(self, pk, poll_key):
        if not self.cfg["enabled"]:
            return 0
        try:
            with self.lock, self.db:
                self._maybe_tick()
                pk = self._acct(pk)
                _, cnt = self._count_today(pk, "vote")
                if cnt >= self.cfg["vote_cap_n"]:
                    return 0
                n = self._mint(pk, "vote", self.cfg["vote_pts"], ref="vote:%s:%s" % (poll_key, pk))
                if n:
                    self._quests(pk)
                return n
        except Exception:
            log.exception("earn_vote")
            return 0

    def earn_vote_alignment(self, pk, poll_key):
        if not self.cfg["enabled"]:
            return 0
        try:
            with self.lock, self.db:
                pk = self._acct(pk)
                return self._mint(pk, "vote_align", self.cfg["vote_align_pts"], ref="align:%s:%s" % (poll_key, pk))
        except Exception:
            log.exception("earn_vote_alignment")
            return 0

    # ───────────────────────── مهام أسبوعية ─────────────────────────
    def quest_progress(self, pk):
        week = self.week_of(self._day())
        out = []
        with self.lock:
            for q in self.cfg["quests"]:
                have = int(self.db.execute("SELECT COUNT(*) FROM eco_ledger WHERE pk=? AND week=? AND kind=?",
                                           (str(pk), week, q["kind"])).fetchone()[0])
                done = bool(self.db.execute("SELECT 1 FROM eco_ledger WHERE kind='quest' AND ref=?",
                                            ("quest:%d:%s:%s" % (week, q["id"], pk),)).fetchone())
                out.append({"id": q["id"], "name": q["name"], "need": q["need"], "have": min(have, q["need"]),
                            "reward": self._amt(q["reward"]), "done": done})
        return out

    def _quests(self, pk):
        week = self.week_of(self._day())
        for q in self.cfg["quests"]:
            have = int(self.db.execute("SELECT COUNT(*) FROM eco_ledger WHERE pk=? AND week=? AND kind=?",
                                       (pk, week, q["kind"])).fetchone()[0])
            if have >= q["need"]:
                n = self._mint(pk, "quest", self._amt(q["reward"]), ref="quest:%d:%s:%s" % (week, q["id"], pk),
                               score=q["reward"])
                if n:
                    self.notice(pk, "🎯 أنجزت مهمة «%s» وخذت %d نقطة!" % (q["name"], n))

    # ───────────────────────── إحالات ─────────────────────────
    @staticmethod
    def referral_code(pk):
        return "R%x" % int(pk)

    def use_referral(self, pk, code):
        """يرجّع (ok, msg_key). المكافأة تنصرف بعد referral_days أيام نشاط."""
        with self.lock, self.db:
            pk = self._acct(pk)
            m = re.fullmatch(r"[Rr]([0-9a-fA-F]{1,16})", (code or "").strip())
            if not m:
                return False, "bad"
            ref_pk = str(int(m.group(1), 16))
            if ref_pk == pk:
                return False, "self"
            if not self.db.execute("SELECT 1 FROM eco_accounts WHERE pk=?", (ref_pk,)).fetchone():
                return False, "unknown"
            a = self.db.execute("SELECT referrer, created_day FROM eco_accounts WHERE pk=?", (pk,)).fetchone()
            if a[0]:
                return False, "already"
            if self._day() - int(a[1]) > 3:
                return False, "old"
            self.db.execute("UPDATE eco_accounts SET referrer=? WHERE pk=?", (ref_pk, pk))
            return True, "ok"

    def _after_checkin(self, pk):
        r = self.db.execute("SELECT referrer, checkins FROM eco_accounts WHERE pk=?", (pk,)).fetchone()
        ref_pk, n = r[0], int(r[1]) + 1       # الصف قبل تحديث checkins
        if not ref_pk or n != self.cfg["referral_days"]:
            return
        month_ago = self._day() - 30
        got = int(self.db.execute("SELECT COUNT(*) FROM eco_ledger WHERE pk=? AND kind='referral' AND day>? "
                                  "AND delta>=?", (ref_pk, month_ago, 1)).fetchone()[0])
        if got >= self.cfg["referral_month_cap"]:
            return
        a = self._mint(ref_pk, "referral", self._amt(self.cfg["referral_referrer"]), ref="referral:%s:r" % pk)
        b = self._mint(pk, "referral", self._amt(self.cfg["referral_referee"]), ref="referral:%s:e" % pk)
        if a:
            self.notice(ref_pk, "🤝 صديقك اللي دعيته صار نشيط! خذت %d نقطة." % a)
        if b:
            self.notice(pk, "🤝 مكافأة الدعوة: %d نقطة." % b)

    # ───────────────────────── مصارف ─────────────────────────
    def price(self, item, pk=None, qty=1):
        base = self.cfg["prices"].get(item)
        if base is None:
            raise EcoError("unknown item " + item)
        if not base:
            return 0                                   # سعر صفر = مجاني (ما ينطبق عليه حد أدنى ولا مضاعف)
        if item == "story":
            base = min(base * max(1, qty), self.cfg["story_cap"])
        elif qty > 1:
            base *= qty
        disc = 0.0
        if pk is not None:
            r = self.db.execute("SELECT score FROM eco_accounts WHERE pk=?", (str(pk),)).fetchone()
            if r:
                disc = self.rank_of(int(r[0]))["discount"]
        return max(1, int(round(base * self.m_price * (1 - disc))))

    def charge(self, pk, item, ref=None, qty=1):
        """يرجّع (ok, cost, balance_after). نفس ref مرتين = ما ينخصم ثاني (ok=True)."""
        pk = str(pk)
        if not self.cfg["enabled"] or pk in self.free or self.cfg["prices"].get(item) == 0:
            return True, 0, self.balance(pk)           # مجاني: بدون خصم ولا قيد
        with self.lock, self.db:
            self._maybe_tick()
            self._acct(pk)
            cost = self.price(item, pk, qty)
            day = self._day()
            bal = int(self.db.execute("SELECT balance FROM eco_accounts WHERE pk=?", (pk,)).fetchone()[0])
            if ref is not None:
                prev = self.db.execute("SELECT delta FROM eco_ledger WHERE kind=? AND ref=?",
                                       ("spend:" + item, str(ref))).fetchone()
                if prev:
                    return True, -int(prev[0]), bal
            self._day_add(day, attempts=1)
            if bal < cost:
                self._day_add(day, denied=1)
                return False, cost, bal
            self._post(pk, "spend:" + item, -cost, ref=str(ref) if ref is not None else None, flow="burn")
            return True, cost, bal - cost

    def refund(self, pk, ref, amount=None):
        """يرجّع ما انخصم على هذا ref (كله، أو جزء amount). مرة وحدة لكل نوع."""
        pk, ref = str(pk), str(ref)
        with self.lock, self.db:
            rows = self.db.execute("SELECT kind, delta FROM eco_ledger WHERE pk=? AND ref=? AND kind LIKE 'spend:%'",
                                   (pk, ref)).fetchall()
            total = 0
            for kind, delta in rows:
                back = -int(delta) if amount is None else min(int(amount), -int(delta))
                rref = ref if amount is None else ref + "#part"
                if back > 0 and self._post(pk, "refund:" + kind[6:], back, ref=rref, flow="unburn"):
                    total += back
            return total

    def can_afford(self, pk, item, qty=1):
        if not self.cfg["enabled"] or str(pk) in self.free:
            return True
        with self.lock:
            return self.balance(pk) >= self.price(item, pk, qty)

    # ───────────────────────── هدايا ─────────────────────────
    def transfer(self, src, dst, amount):
        """يرجّع (ok, msg_key, received)."""
        src, dst, amount = str(src), str(dst), int(amount)
        c = self.cfg
        if src == dst:
            return False, "self", 0
        if amount < c["gift_min"]:
            return False, "min", 0
        with self.lock, self.db:
            self._maybe_tick()
            self._acct(src); self._acct(dst)
            if int(self.db.execute("SELECT score FROM eco_accounts WHERE pk=?", (src,)).fetchone()[0]) < c["gift_min_score"]:
                return False, "new", 0
            today = int(-self.db.execute("SELECT COALESCE(SUM(delta),0) FROM eco_ledger WHERE pk=? AND kind='gift_out' "
                                         "AND day=?", (src, self._day())).fetchone()[0])
            if today + amount > c["gift_daily_cap"]:
                return False, "cap", 0
            if self.balance(src) < amount:
                return False, "funds", 0
            tax = max(1, int(round(amount * c["gift_tax"])))
            got = amount - tax
            tid = uuid.uuid4().hex
            self._post(src, "gift_out", -amount, ref=tid + ":o")
            self._post(dst, "gift_in", got, ref=tid + ":i")
            self._day_add(self._day(), burned=tax)
            return True, "ok", got

    # ───────────────────────── لقب مميز ─────────────────────────
    def set_title(self, pk, text):
        """يرجّع (ok, msg_key, cost)."""
        c = self.cfg
        text = " ".join((text or "").split())
        if not text or len(text) > c["title_max_len"] or re.search(r"[@#]|https?:|www\.|\.com", text, re.I):
            return False, "bad", 0
        with self.lock, self.db:
            self._maybe_tick()
            pk = self._acct(pk)
            r = self.db.execute("SELECT score,title FROM eco_accounts WHERE pk=?", (pk,)).fetchone()
            if int(r[0]) < c["title_min_score"]:
                return False, "rank", 0
            if r[1] == text:
                return False, "same", 0
            base = c["title_change"] if r[1] else c["title_first"]
            cost = max(1, int(round(base * self.m_price)))
            if pk not in self.free:
                if self.balance(pk) < cost:
                    return False, "funds", cost
                self._post(pk, "spend:title", -cost, flow="burn")
            else:
                cost = 0
            self.db.execute("UPDATE eco_accounts SET title=? WHERE pk=?", (text, pk))
            return True, "ok", cost

    # ───────────────────────── تحديات ─────────────────────────
    def duel_offer(self, a, b, stake):
        """يرجّع (ok, msg_key, duel_id)."""
        a, b, stake = str(a), str(b), int(stake)
        c = self.cfg
        if a == b:
            return False, "self", 0
        if not c["duel_min"] <= stake <= c["duel_max"]:
            return False, "stake", 0
        with self.lock, self.db:
            self._maybe_tick()
            self._acct(a); self._acct(b)
            for p in (a, b):
                if int(self.db.execute("SELECT score FROM eco_accounts WHERE pk=?", (p,)).fetchone()[0]) < c["duel_min_score"]:
                    return False, "new_a" if p == a else "new_b", 0
            if self.db.execute("SELECT 1 FROM eco_duels WHERE state IN ('offer','active') AND (a IN (?,?) OR b IN (?,?))",
                               (a, b, a, b)).fetchone():
                return False, "busy", 0
            if self.balance(a) < stake:
                return False, "funds", 0
            cur = self.db.execute("INSERT INTO eco_duels(a,b,stake,state,created) VALUES(?,?,?,'offer',?)",
                                  (a, b, stake, self.clock()))
            did = cur.lastrowid
            self._post(a, "duel_escrow", -stake, ref="duel:%d:a" % did)
            return True, "ok", did

    def duel_pending_for(self, pk):
        with self.lock:
            r = self.db.execute("SELECT id,a,stake FROM eco_duels WHERE state='offer' AND b=? ORDER BY id DESC LIMIT 1",
                                (str(pk),)).fetchone()
            return None if r is None else {"id": r[0], "a": r[1], "stake": r[2]}

    def duel_accept(self, pk):
        """يرجّع (ok, msg_key, duel_dict)."""
        with self.lock, self.db:
            self._maybe_tick()
            d = self.duel_pending_for(pk)
            if not d:
                return False, "none", None
            if self.balance(pk) < d["stake"]:
                return False, "funds", d
            now = self.clock()
            self._post(pk, "duel_escrow", -d["stake"], ref="duel:%d:b" % d["id"])
            self.db.execute("UPDATE eco_duels SET state='active', start=?, end=? WHERE id=?",
                            (now, now + self.cfg["duel_hours"] * 3600, d["id"]))
            return True, "ok", d

    def duel_decline(self, pk):
        with self.lock, self.db:
            d = self.duel_pending_for(pk)
            if not d:
                return False, "none", None
            self._cancel_offer(d["id"], d["a"], d["stake"], "declined")
            self.notice(d["a"], "❌ رفض التحدي. رجعنا لك %d نقطة." % d["stake"])
            return True, "ok", d

    def _cancel_offer(self, did, a, stake, state):
        self._post(a, "duel_refund", stake, ref="duel:%d:ra" % did)
        self.db.execute("UPDATE eco_duels SET state=? WHERE id=?", (state, did))

    def duel_status(self, pk):
        with self.lock:
            r = self.db.execute("SELECT id,a,b,stake,state,start,end FROM eco_duels WHERE state IN ('offer','active') "
                                "AND (a=? OR b=?) ORDER BY id DESC LIMIT 1", (str(pk), str(pk))).fetchone()
            if not r:
                return None
            d = dict(zip(("id", "a", "b", "stake", "state", "start", "end"), tuple(r)))
            if d["state"] == "active":
                d["a_score"] = self._score_sum(d["a"], since=d["start"], until=d["end"])
                d["b_score"] = self._score_sum(d["b"], since=d["start"], until=d["end"])
            return d

    def _resolve_duels(self):
        now = self.clock()
        c = self.cfg
        for r in self.db.execute("SELECT id,a,stake FROM eco_duels WHERE state='offer' AND created<?",
                                 (now - c["duel_offer_minutes"] * 60,)).fetchall():
            self._cancel_offer(r[0], r[1], r[2], "expired")
            self.notice(r[1], "⌛ انتهت مهلة التحدي بدون رد. رجعنا لك %d نقطة." % r[2])
        for r in self.db.execute("SELECT id,a,b,stake,start,end FROM eco_duels WHERE state='active' AND end<=?",
                                 (now,)).fetchall():
            did, a, b, stake, st, en = r
            sa, sb = self._score_sum(a, since=st, until=en), self._score_sum(b, since=st, until=en)
            pot = 2 * stake
            if max(sa, sb) < c["duel_min_win_score"] or sa == sb:
                self._post(a, "duel_refund", stake, ref="duel:%d:ra" % did)
                self._post(b, "duel_refund", stake, ref="duel:%d:rb" % did)
                win, msg = None, "🤝 انتهى التحدي بالتعادل (أو بدون نشاط كافي). رجعنا نقاطكم."
                self.notice(a, msg); self.notice(b, msg)
            else:
                win, lose = (a, b) if sa > sb else (b, a)
                fee = max(1, int(round(pot * c["duel_fee"])))
                self._post(win, "duel_win", pot - fee, ref="duel:%d:w" % did)
                self._day_add(self._day(now), burned=fee)
                self.notice(win, "🏆 فزت بالتحدي! خذت %d نقطة (بعد رسوم %d)." % (pot - fee, fee))
                self.notice(lose, "😅 خسرت التحدي (%d مقابل %d). حظ أوفر!" % (min(sa, sb), max(sa, sb)))
            self.db.execute("UPDATE eco_duels SET state='done', winner=?, a_score=?, b_score=? WHERE id=?",
                            (win, sa, sb, did))

    # ───────────────────────── متصدرين ─────────────────────────
    def leaderboard(self, period="week", limit=10):
        day = self._day()
        with self.lock:
            if period == "week":
                rows = self.db.execute(
                    "SELECT l.pk, SUM(l.score) s FROM eco_ledger l WHERE l.week=? GROUP BY l.pk HAVING s>0 "
                    "ORDER BY s DESC, MIN(l.id) LIMIT ?", (self.week_of(day), limit)).fetchall()
            elif period == "season":
                d0, d1 = self._season_range(self.season_of(day))
                rows = self.db.execute(
                    "SELECT l.pk, SUM(l.score) s FROM eco_ledger l WHERE l.day>=? AND l.day<? GROUP BY l.pk "
                    "HAVING s>0 ORDER BY s DESC, MIN(l.id) LIMIT ?", (d0, d1, limit)).fetchall()
            else:
                rows = self.db.execute("SELECT pk, score s FROM eco_accounts WHERE score>0 "
                                       "ORDER BY score DESC, created_day LIMIT ?", (limit,)).fetchall()
            out = []
            for pk, s in rows:
                a = self.db.execute("SELECT username,title,score FROM eco_accounts WHERE pk=?", (pk,)).fetchone()
                out.append({"pk": pk, "username": a[0] or "", "title": a[1] or "", "score": int(s),
                            "rank": self.rank_of(int(a[2])), "level": self.level_of(int(a[2]))["level"]})
            return out

    def my_place(self, pk, period="week"):
        board = self.leaderboard(period, 1000)
        for i, r in enumerate(board, 1):
            if r["pk"] == str(pk):
                return i, r["score"]
        return None, 0

    # ───────────────────────── إدارة ─────────────────────────
    def admin_grant(self, pk, amount, by=None):
        with self.lock, self.db:
            pk = self._acct(pk)
            amount = int(amount)
            if amount >= 0:
                return self._mint(pk, "admin_grant", amount, ref="admin:%s" % uuid.uuid4().hex)
            take = min(-amount, self.balance(pk))
            if take:
                self._post(pk, "admin_take", -take, ref="admin:%s" % uuid.uuid4().hex, flow="burn")
            return -take

    def dashboard(self):
        with self.lock:
            d = self._day()
            W = self.cfg["ctl"]["window"]
            r = self.db.execute("SELECT COALESCE(SUM(minted),0), COALESCE(SUM(burned),0), COALESCE(SUM(decayed),0), "
                                "COALESCE(SUM(attempts),0), COALESCE(SUM(denied),0) FROM eco_day WHERE day>? AND day<=?",
                                (d - W, d)).fetchone()
            M, B, D, att, den = (int(x) for x in r)
            supply = int(self.db.execute("SELECT COALESCE(SUM(balance),0) FROM eco_accounts").fetchone()[0])
            n = int(self.db.execute("SELECT COUNT(*) FROM eco_accounts WHERE balance>0").fetchone()[0])
            top = self.db.execute("SELECT COALESCE(SUM(b),0) FROM (SELECT balance b FROM eco_accounts "
                                  "ORDER BY balance DESC LIMIT 10)").fetchone()[0]
            k = self.cfg["ctl"]["k"]
            return {"supply": supply, "holders": n, "minted7": M, "burned7": B, "decayed7": D,
                    "ratio": round((M + k) / (B + k), 3), "m_earn": round(self.m_earn, 3),
                    "m_price": round(self.m_price, 3), "decay": round(self.decay_rate, 4),
                    "top10_share": round(top / supply, 3) if supply else 0.0,
                    "deny_rate": round(den / att, 3) if att else 0.0}

    def ledger_ok(self):
        """فحص السلامة: مجموع قيود كل حساب = رصيده."""
        with self.lock:
            bad = self.db.execute(
                "SELECT a.pk FROM eco_accounts a LEFT JOIN (SELECT pk, SUM(delta) s FROM eco_ledger GROUP BY pk) l "
                "ON l.pk=a.pk WHERE a.balance <> COALESCE(l.s,0)").fetchall()
            return not bad

    # ───────────────────────── مراقب التوازن (يومي) ─────────────────────────
    def maintenance(self):
        """تستدعيها حلقة البوت: تنفذ أيام فاتت + تحسم تحديات."""
        if not self.cfg["enabled"]:
            return
        with self.lock, self.db:
            self._maybe_tick()
            self._resolve_duels()

    def _maybe_tick(self):
        today = self._day()
        last = self._p("last_tick_day", None) if self._last_tick_cache is None else self._last_tick_cache
        if last is None:
            self._setp("last_tick_day", today - 1)
            self._last_tick_cache = today - 1
            return
        last = int(last)
        if last >= today - 1:
            self._last_tick_cache = last
            return
        for d in range(max(last + 1, today - 14), today):
            self._tick_day(d)
            self._setp("last_tick_day", d)
        self._last_tick_cache = today - 1

    def _tick_day(self, d):
        self._apply_decay(d)
        self._control(d)
        if self.week_of(d + 1) != self.week_of(d):
            self._finalize_week(self.week_of(d), d)
        if self.season_of(d + 1) != self.season_of(d):
            self._finalize_season(self.season_of(d))

    def _apply_decay(self, d):
        rate = self._p("decay", 0.0)
        cap = self.cfg["hoard_cap"]
        if rate <= 0:
            return
        total = 0
        for pk, bal in self.db.execute("SELECT pk, balance FROM eco_accounts WHERE balance>?", (cap,)).fetchall():
            cut = int((bal - cap) * rate)
            if cut > 0 and pk not in self.free:
                if self._post(pk, "decay", -cut, ref="decay:%s:%d" % (pk, d)):
                    total += cut
        if total:
            self._day_add(d, burned=total, decayed=total)

    def _control(self, d):
        c = self.cfg["ctl"]
        W, k = c["window"], c["k"]
        M, B, att, den = (int(x) for x in self.db.execute(
            "SELECT COALESCE(SUM(minted),0), COALESCE(SUM(burned),0), COALESCE(SUM(attempts),0), "
            "COALESCE(SUM(denied),0) FROM eco_day WHERE day>? AND day<=?", (d - W, d)).fetchone())
        e = math.log((M + k) / (max(B, 0) + k))
        le, lp, dec = self._p("le"), self._p("lp"), self._p("decay")
        lo_e, hi_e = math.log(c["earn_min"]), math.log(c["earn_max"])
        lo_p, hi_p = math.log(c["price_min"]), math.log(c["price_max"])
        band = math.log(1 + c["band"])
        if e > band:                                   # تضخم: ننتج أكثر من المحروق
            s = min(c["max_step"], c["gain"] * (e - band) + 0.006)
            le, lp = max(lo_e, le - s / 2), min(hi_p, lp + s / 2)
            dec = min(c["decay_max"], dec + c["decay_step"]) if e > 2 * band else max(0.0, dec - c["decay_step"] / 2)
        elif e < -band:                                # انكماش: نحرق أكثر مما ننتج
            s = min(c["max_step"], c["gain"] * (-e - band) + 0.006)
            le, lp = min(hi_e, le + s / 2), max(lo_p, lp - s / 2)
            dec = max(0.0, dec - c["decay_step"])
        else:                                          # متوازن: نرجع المضاعفات للوضع الطبيعي ببطء
            le, lp = le * 0.97, lp * 0.97
            dec = max(0.0, dec - c["decay_step"])
            if att >= 20 and den / att > c["deny_hi"]:   # الناس ما تقدر تشتري: نرفع الربح شوي
                le = min(hi_e, le + 0.01)
        self._setp("le", le); self._setp("lp", lp); self._setp("decay", dec)

    def _finalize_week(self, week, last_day):
        c = self.cfg
        rows = self.db.execute("SELECT pk, SUM(score) s FROM eco_ledger WHERE week=? GROUP BY pk HAVING s>=? "
                               "ORDER BY s DESC, MIN(id) LIMIT ?",
                               (week, c["weekly_prize_min_score"], len(c["weekly_prizes"]))).fetchall()
        medals = ["🥇", "🥈", "🥉"]
        for i, (pk, s) in enumerate(rows):
            n = self._mint(pk, "prize", self._amt(c["weekly_prizes"][i]), ref="prize:%d:%d" % (week, i + 1), score=0)
            if n:
                self.notice(pk, "%s مبروك! المركز %d بالمتصدرين الأسبوعي (%d نشاط) — جائزتك %d نقطة." %
                            (medals[i], i + 1, s, n))

    def _finalize_season(self, season):
        d0, d1 = self._season_range(season)
        rows = self.db.execute("SELECT pk, SUM(score) s FROM eco_ledger WHERE day>=? AND day<? GROUP BY pk HAVING s>0 "
                               "ORDER BY s DESC, MIN(id) LIMIT 3", (d0, d1)).fetchall()
        for i, (pk, s) in enumerate(rows, 1):
            self.db.execute("INSERT OR IGNORE INTO eco_seasons(season,place,pk,score) VALUES(?,?,?,?)",
                            (season, i, pk, int(s)))
            if i == 1:
                self.db.execute("UPDATE eco_accounts SET season_wins=season_wins+1 WHERE pk=?", (pk,))
                self.notice(pk, "👑 بطل موسم %d! انضفت لقائمة الأبطال." % season)
