# -*- coding: utf-8 -*-
"""أوامر النقاط بالعربي (تشتغل بالدايركت وبالكروب) — فوق محرّك economy.py"""

import re
import threading

from economy import LEVEL_RANKS, xp_for_level

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
INVISIBLE = re.compile("[​-‏‪-‮⁦-⁩﻿]")

ITEM_NAMES = [
    ("video_sd", "🎬 فيديو جودة عادية"), ("video_hd", "🎬 فيديو HD"), ("video_fhd", "🎬 فيديو Full HD"),
    ("photo", "🖼 صورة"), ("story", "📸 ستوري (للواحدة)"), ("ig_info", "📷 معلومات حساب انستا"),
    ("tt_info", "🎵 معلومات حساب تيك توك"), ("list", "👥 قائمة متابعين/يتابعهم"),
    ("ai_dm", "🤖 سؤال للذكاء الاصطناعي (خاص)"), ("ai_group", "🤖 سؤال للذكاء الاصطناعي (كروب)"),
]

K_BAL = {"نقاطي", "رصيدي", "رصيد", "نقاط", "حسابي", "بروفايلي"}
K_DAILY = {"يومي", "راتب", "راتبي", "هدية", "يومية", "الراتب"}
K_TOP = {"المتصدرين", "متصدرين", "توب", "ترتيب", "الترتيب", "المتصدر", "top"}
K_SHOP = {"متجر", "المتجر", "اسعار", "الاسعار", "أسعار", "الأسعار", "اسعاري", "رتب", "الرتب", "مستويات", "المستويات"}
K_QUEST = {"مهام", "المهام", "مهامي"}
K_GIFT = {"تحويل", "اهدي", "أهدي", "هدية_لـ", "حول"}
K_DUEL = {"تحدي", "تحدّي"}
K_TITLE = {"لقبي", "عنواني"}
K_INVITE = {"دعوة", "دعوتي", "رابطي"}
K_REF = {"احالة", "إحالة", "إحاله"}
K_ECON = {"اقتصاد", "الاقتصاد"}
K_GRANT = {"منح", "اعطاء"}
K_TAKE = {"خصم"}
K_POINTS_HELP = {"نقاط_مساعدة", "اوامر_النقاط", "شرح_النقاط"}


def norm(text):
    t = INVISIBLE.sub("", text or "").translate(AR_DIGITS).strip()
    return re.sub(r"\s+", " ", t)


def fmt_n(n):
    return f"{int(n):,}"


def fmt_wait(s):
    h, m = divmod(max(0, int(s)) // 60, 60)
    return (f"{h} ساعة و{m} دقيقة" if h else f"{m} دقيقة")


class PointsUI:
    def __init__(self, eco, owner_pk=None, brand="@V6IL9V", get_pk=None):
        """get_pk(username)->pk|None: اختياري للبحث عن مستخدم برا قاعدة النقاط."""
        self.eco = eco
        self._tl = threading.local()
        self.owner_pk = str(owner_pk) if owner_pk else None
        self.brand = brand
        self.get_pk = get_pk

    # ───────────── مساعدات
    def _name(self, a):
        base = f"@{a['username']}" if a.get("username") else "مستخدم"
        return f"{base} «{a['title']}»" if a.get("title") else base

    def _find(self, username):
        u = (username or "").lstrip("@").lower()
        with self.eco.lock:
            r = self.eco.db.execute("SELECT pk FROM eco_accounts WHERE lower(username)=? LIMIT 1", (u,)).fetchone()
        if r:
            return str(r[0])
        if self.get_pk:
            try:
                return self.get_pk(u)
            except Exception:
                return None
        return None

    def is_owner(self, pk):
        return bool(self.owner_pk) and str(pk) == self.owner_pk

    def is_command(self, text):
        return self._split(text) is not None

    def _split(self, text):
        t = norm(text)
        if not t:
            return None
        toks = t.split(" ")
        first = toks[0].lower()
        groups = [(K_BAL, "bal"), (K_DAILY, "daily"), (K_TOP, "top"), (K_SHOP, "shop"), (K_QUEST, "quest"),
                  (K_GIFT, "gift"), (K_DUEL, "duel"), (K_TITLE, "title"), (K_INVITE, "invite"), (K_REF, "ref"),
                  (K_ECON, "econ"), (K_GRANT, "grant"), (K_TAKE, "take"), (K_POINTS_HELP, "phelp")]
        for kws, name in groups:
            if first in kws:
                return name, toks[1:]
        if t in ("قبول تحدي", "قبول التحدي", "قبلت التحدي", "اقبل التحدي"):
            return "duel_yes", []
        if t in ("رفض تحدي", "رفض التحدي", "ارفض التحدي"):
            return "duel_no", []
        return None

    # ───────────── المدخل الرئيسي
    def handle(self, pk, username, text, where="dm"):
        """يرجّع نص الرد، أو None إذا النص مو أمر نقاط."""
        return self.handle_ex(pk, username, text, where)[0]

    def _set_card(self, spec):
        self._tl.card = spec

    def handle_ex(self, pk, username, text, where="dm"):
        """(نص الرد، مواصفات بطاقة أو None). البطاقة اختيارية: المضيف يرسمها لو قدر ويرسل النص دائماً."""
        self._tl.card = None
        out = self._handle(pk, username, text, where)
        card, self._tl.card = getattr(self._tl, "card", None), None
        return out, (card if out else None)

    def _handle(self, pk, username, text, where):
        sp = self._split(text)
        if not sp:
            return None
        cmd, args = sp
        eco = self.eco
        if not eco.cfg["enabled"]:
            return "ℹ️ نظام النقاط متوقف حالياً."
        pk = str(pk)
        eco.ensure(pk, username)
        fn = getattr(self, "c_" + cmd)
        return fn(pk, username, args, where)

    # ───────────── الأوامر





    def _target_amount(self, args):
        user = amount = None
        for a in args:
            if a.startswith("@") or (re.fullmatch(r"[A-Za-z_.][\w.]*", a) and user is None):
                user = a.lstrip("@")
            elif a.isdigit():
                amount = int(a)
        return user, amount









    def _lv(self, pk):
        a = self.eco.account(pk)
        return a, a["level"], a["rank"]

    @staticmethod
    def _bar(p, n=10):
        k = int(round(max(0.0, min(1.0, p)) * n))
        return "▓" * k + "░" * (n - k)

    def c_bal(self, pk, username, args, where):
        a, lv, r = self._lv(pk)
        lines = [f"🎖 مستواك: {lv['level']}/100 — {r['emoji']} {r['name']}",
                 f"✨ نقاط التفاعل: {fmt_n(a['score'])}"]
        if lv["max"]:
            lines.append("👑 وصلت أعلى مستوى!")
        else:
            lines.append(f"⬆️ {self._bar(lv['progress'])} باقي {fmt_n(lv['need'] - lv['into'])} للمستوى {lv['level'] + 1}")
        if r["next_at"]:
            nlv = next((l for l in range(1, 101) if xp_for_level(l) >= r["next_at"]), 100)
            lines.append(f"🏅 الرتبة الجاية: {r['next_name']} عند المستوى {nlv}")
        place, sc = self.eco.my_place(pk, "week")
        lines.append(f"🏁 هذا الأسبوع: {fmt_n(a['week_score'])} نقطة" + (f" — المركز {place}" if place else ""))
        if a["title"]:
            lines.append(f"🏷 لقبك: {a['title']}")
        lines.append("\nاكتب: توب | مهام | رتب")
        rows = [{"text": "التقدم للمستوى " + str(lv["level"] + 1), "value": f"{fmt_n(lv['into'])}/{fmt_n(lv['need'])}",
                 "progress": lv["progress"]}] if not lv["max"] else []
        self._set_card({"kind": "stat", "title": "مستواك", "me": True, "note": "المستويات",
                        "stats": [(f"{lv['level']}/100", "المستوى", True), (r["name"], "الرتبة"),
                                  (fmt_n(a["score"]), "نقاط التفاعل"), (fmt_n(a["week_score"]), "هذا الأسبوع")],
                        "rows": rows})
        return "\n".join(lines)

    def c_daily(self, pk, username, args, where):
        return "ℹ️ ما في راتب يومي. مستواك يرتفع بتفاعلك بالكروب: رسائل، ردود، تصويت، مهام. اكتب «نقاطي» تشوف مستواك."

    def c_top(self, pk, username, args, where):
        period = "week"
        if args:
            period = {"موسم": "season", "الموسم": "season", "شهر": "season", "الشهر": "season",
                      "الكل": "all", "كل": "all", "عام": "all", "اسبوع": "week", "الاسبوع": "week"}.get(args[0], "week")
        title = {"week": "🏆 متصدرين الأسبوع", "season": "👑 متصدرين الموسم (الشهر)",
                 "all": "🌟 الأعلى مستوى (كل الأوقات)"}[period]
        rows = self.eco.leaderboard(period, 10)
        if not rows:
            return title + "\nما أحد بعد. تفاعل وكون الأول!"
        medals = ["🥇", "🥈", "🥉"]
        lines = [title]
        for i, r in enumerate(rows, 1):
            m = medals[i - 1] if i <= 3 else f"{i}."
            nm = f"@{r['username']}" if r["username"] else "مستخدم"
            t = f" «{r['title']}»" if r["title"] else ""
            lines.append(f"{m} {nm}{t} {r['rank']['emoji']} مستوى {r['level']} — {fmt_n(r['score'])}")
        self._set_card({"kind": "list", "title": title.split(" ", 1)[1], "subtitle": "لوحة الصدارة", "note": "توب",
                        "rows": [{"text": f"@{r['username']}" if r["username"] else "مستخدم", "pk": r["pk"],
                                  "sub": f"مستوى {r['level']} · {r['rank']['name']} · {fmt_n(r['score'])} نقطة"
                                         + (f" · «{r['title']}»" if r["title"] else "")} for r in rows]})
        place, sc = self.eco.my_place(pk, period if period != "all" else "week")
        if period != "all":
            lines.append(f"\nمركزك: {place} ({fmt_n(sc)})" if place else "\nما عندك نشاط بهالفترة بعد.")
        if period == "week":
            pr = self.eco.cfg["weekly_prizes"]
            lines.append(f"🎁 جوائز نهاية الأسبوع: {pr[0]}/{pr[1]}/{pr[2]} نقطة تفاعل للثلاثة الأوائل")
        return "\n".join(lines)

    def c_shop(self, pk, username, args, where):
        """سلّم الرتب والمستويات (مكان المتجر القديم): كل الخدمات مجانية."""
        a, lv, r = self._lv(pk)
        lines = ["🎖 الرتب والمستويات (من التفاعل بالكروب):"]
        for (first, name, emoji), nxt in zip(LEVEL_RANKS, LEVEL_RANKS[1:] + [(101, "", "")]):
            span = f"{first}" if nxt[0] - 1 == first else f"{first}–{nxt[0] - 1}"
            lines.append(f"{emoji} {name}: مستوى {span} (من {fmt_n(xp_for_level(first))} نقطة)")
        lines.append(f"\nأنت: مستوى {lv['level']} — {r['emoji']} {r['name']}")
        lines.append("كل الخدمات (تحميل/ذكاء/معلومات) مجانية.")
        self._set_card({"kind": "stat", "title": "الرتب والمستويات", "subtitle": "من التفاعل بالكروب", "me": True,
                        "note": "رتب", "stats": [(f"{lv['level']}/100", "مستواك", True), (r["name"], "رتبتك")],
                        "rows": [{"text": f"{name}", "sub": f"المستوى {first}+", "value": fmt_n(xp_for_level(first))}
                                 for first, name, emoji in [(f, n, e) for f, n, e in LEVEL_RANKS]]})
        return "\n".join(lines)

    def c_quest(self, pk, username, args, where):
        lines = ["🎯 مهام الأسبوع:"]
        qs = list(self.eco.quest_progress(pk))
        for q in qs:
            mark = "✅" if q["done"] else "▫️"
            lines.append(f"{mark} {q['name']}: {q['have']}/{q['need']} ← جائزة {q['reward']} نقطة")
        lines.append("\nالمهام تنحسب تلقائياً من تفاعلك بالكروب: رسائل، تصويت، ردود عليك.")
        self._set_card({"kind": "stat", "title": "مهام الأسبوع", "me": True, "note": "مهام",
                        "stats": [(f"{sum(1 for q in qs if q['done'])}/{len(qs)}", "منجزة", True)],
                        "rows": [{"text": q["name"], "value": f"{q['have']}/{q['need']}",
                                  "sub": f"الجائزة {q['reward']} نقطة", "progress": min(1, q["have"] / max(1, q["need"]))}
                                 for q in qs]})
        return "\n".join(lines)

    def _na(self, pk, username, args, where):
        return "ℹ️ هذا الأمر ملغى: النقاط هسة مستويات ورتب (لحد 100) تجي من التفاعل بالكروب بس."

    c_gift = c_duel = c_duel_yes = c_duel_no = c_title = c_invite = c_ref = _na

    def c_phelp(self, pk, username, args, where):
        return ("🎖 أوامر المستويات:\nنقاطي — مستواك ورتبتك\nتوب — المتصدرين\nرتب — سلّم الرتب والمستويات\n"
                "مهام — مهام الأسبوع\n\nتتقدم بالتفاعل بالكروب (رسائل، ردود، تصويت، مهام). كل الخدمات مجانية.")

    # ───────────── أوامر المالك
    def c_econ(self, pk, username, args, where):
        if not self.is_owner(pk):
            return None
        d = self.eco.dashboard()
        return (f"📊 الاقتصاد (آخر 7 أيام)\nالمعروض: {fmt_n(d['supply'])} نقطة عند {d['holders']} حساب\n"
                f"المُنتَج: {fmt_n(d['minted7'])} | المحروق: {fmt_n(d['burned7'])} (تآكل {fmt_n(d['decayed7'])})\n"
                f"النسبة: {d['ratio']} (الهدف 1.0)\nمضاعف الربح: ×{d['m_earn']} | مضاعف الأسعار: ×{d['m_price']}\n"
                f"معدل التآكل اليومي: {d['decay'] * 100:.1f}%\nرفض شراء لعدم الرصيد: {d['deny_rate'] * 100:.0f}%\n"
                f"تركّز أعلى 10: {d['top10_share'] * 100:.0f}%")

    def _admin_amount(self, pk, args, sign):
        if not self.is_owner(pk):
            return None
        user, amount = self._target_amount(args)
        if not user or not amount:
            return "الصيغة: منح @يوزر 100"
        dst = self._find(user)
        if not dst:
            return f"ما أعرف @{user}"
        n = self.eco.admin_grant(dst, sign * amount)
        return f"✅ {'منحت' if sign > 0 else 'خصمت'} {abs(n)} نقطة {'لـ' if sign > 0 else 'من'} @{user}"

    def c_grant(self, pk, username, args, where):
        return self._admin_amount(pk, args, 1)

    def c_take(self, pk, username, args, where):
        return self._admin_amount(pk, args, -1)
