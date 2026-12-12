# -*- coding: utf-8 -*-
"""أوامر النقاط بالعربي (تشتغل بالدايركت وبالكروب) — فوق محرّك economy.py"""

import re
import threading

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
K_SHOP = {"متجر", "المتجر", "اسعار", "الاسعار", "أسعار", "الأسعار", "اسعاري"}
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
    def c_bal(self, pk, username, args, where):
        a = self.eco.account(pk)
        r = a["rank"]
        free = " (معفي من الدفع 👑)" if self.eco.is_free(pk) else ""
        lines = [f"💰 رصيدك: {fmt_n(a['balance'])} نقطة{free}",
                 f"{r['emoji']} رتبتك: {r['name']}" + (f" (خصم {int(r['discount'] * 100)}% على الخدمات)" if r["discount"] else "")]
        if r["next_at"]:
            lines.append(f"⬆️ باقي {fmt_n(r['next_at'] - a['score'])} نشاط لرتبة {r['next_name']}")
        lines.append(f"🔥 سلسلة اليومي: {a['streak']} يوم (أفضل: {a['best_streak']})")
        place, sc = self.eco.my_place(pk, "week")
        lines.append(f"🏁 هذا الأسبوع: {fmt_n(a['week_score'])} نشاط" + (f" — المركز {place}" if place else ""))
        if a["title"]:
            lines.append(f"🏷 لقبك: {a['title']}")
        lines.append("\nاكتب: يومي | متجر | مهام | توب")
        rows = []
        if r["next_at"]:
            tot = max(1, r["next_at"])
            rows.append({"text": f"التقدم لرتبة {r['next_name']}", "value": f"{fmt_n(a['score'])}/{fmt_n(r['next_at'])}",
                         "progress": a["score"] / tot})
        if a["title"]:
            rows.append({"text": "لقبك", "value": a["title"]})
        self._set_card({"kind": "stat", "title": "رصيدك", "me": True, "note": "المحفظة",
                        "stats": [(fmt_n(a["balance"]), "نقطة", True), (r["name"], "الرتبة"),
                                  (str(a["streak"]), "سلسلة اليومي"), (fmt_n(a["week_score"]), "نشاط الأسبوع")],
                        "rows": rows})
        return "\n".join(lines)

    def c_daily(self, pk, username, args, where):
        r = self.eco.checkin(pk, username)
        if not r["ok"]:
            return f"⏳ استلمت راتبك اليوم. الجاي بعد {fmt_wait(r['wait_s'])}.\n🔥 سلسلتك: {r['streak']} يوم"
        msg = f"✅ راتبك اليومي: +{r['amount']} نقطة\n🔥 سلسلة {r['streak']} يوم"
        if r["bonus"]:
            msg += f"\n🎁 مكافأة الأسبوع الكامل: +{r['bonus']}"
        else:
            msg += f"\n(كل يوم متتالي يزيد راتبك، وكل 7 أيام مكافأة)"
        self._set_card({"kind": "stat", "title": "راتبك اليومي", "me": True, "note": "يومي",
                        "stats": [(f"+{r['amount']}", "نقطة", True), (str(r["streak"]), "سلسلة (يوم)"),
                                  (fmt_n(self.eco.balance(pk)), "رصيدك")],
                        "rows": [{"text": "مكافأة الأسبوع الكامل", "value": f"+{r['bonus']}"}] if r["bonus"] else []})
        return msg + f"\n💰 رصيدك: {fmt_n(self.eco.balance(pk))}"

    def c_top(self, pk, username, args, where):
        period = "week"
        if args:
            period = {"موسم": "season", "الموسم": "season", "شهر": "season", "الشهر": "season",
                      "الكل": "all", "كل": "all", "عام": "all", "اسبوع": "week", "الاسبوع": "week"}.get(args[0], "week")
        title = {"week": "🏆 متصدرين الأسبوع", "season": "👑 متصدرين الموسم (الشهر)", "all": "🌟 الأعلى رتبة (كل الأوقات)"}[period]
        rows = self.eco.leaderboard(period, 10)
        if not rows:
            return title + "\nما أحد بعد. كون الأول! اكتب: يومي"
        medals = ["🥇", "🥈", "🥉"]
        lines = [title]
        for i, r in enumerate(rows, 1):
            m = medals[i - 1] if i <= 3 else f"{i}."
            nm = f"@{r['username']}" if r["username"] else "مستخدم"
            t = f" «{r['title']}»" if r["title"] else ""
            lines.append(f"{m} {nm}{t} {r['rank']['emoji']} — {fmt_n(r['score'])}")
        self._set_card({"kind": "list", "title": title.split(" ", 1)[1], "subtitle": "لوحة الصدارة", "note": "توب",
                        "rows": [{"text": f"@{r['username']}" if r["username"] else "مستخدم", "pk": r["pk"],
                                  "sub": f"{r['rank']['emoji']} {r['rank']['name']} · {fmt_n(r['score'])} نشاط"
                                         + (f" · «{r['title']}»" if r["title"] else "")} for r in rows]})
        place, sc = self.eco.my_place(pk, period if period != "all" else "week")
        if period != "all":
            lines.append(f"\nمركزك: {place} ({fmt_n(sc)})" if place else "\nما عندك نشاط بهالفترة بعد.")
        if period == "week":
            pr = self.eco.cfg["weekly_prizes"]
            lines.append(f"🎁 جوائز نهاية الأسبوع: {pr[0]}/{pr[1]}/{pr[2]} نقطة (للثلاثة الأوائل)")
        return "\n".join(lines)

    def c_shop(self, pk, username, args, where):
        e = self.eco
        r = e.account(pk)["rank"]
        lines = ["🛒 أسعار الخدمات (بالنقاط):"]
        for key, name in ITEM_NAMES:
            cost = e.price(key, pk)
            lines.append(f"{name}: {cost if cost else 'مجاني 🆓'}")
        lines.append(f"🏷 لقب مميز: {max(1, round(e.cfg['title_first'] * e.m_price))} (للفضة وفوق) — الأمر: لقبي <النص>")
        if r["discount"]:
            lines.append(f"\n{r['emoji']} أسعارك فيها خصم رتبتك {int(r['discount'] * 100)}%")
        lines.append("\n💡 الأسعار تتعدل تلقائياً حسب حركة السوق.")
        lines.append("رصيدك: " + fmt_n(e.balance(pk)))
        self._set_card({"kind": "stat", "title": "المتجر", "subtitle": "أسعار الخدمات بالنقاط", "note": "متجر",
                        "me": True,
                        "stats": [(fmt_n(e.balance(pk)), "رصيدك", True)],
                        "rows": [{"text": name, "value": (str(e.price(key, pk)) if e.price(key, pk) else "مجاني")}
                                 for key, name in ITEM_NAMES][:12]})
        return "\n".join(lines)

    def c_quest(self, pk, username, args, where):
        lines = ["🎯 مهام الأسبوع:"]
        for q in self.eco.quest_progress(pk):
            mark = "✅" if q["done"] else "▫️"
            lines.append(f"{mark} {q['name']}: {q['have']}/{q['need']} ← جائزة {q['reward']}")
        lines.append("\nالمهام تنحسب تلقائياً: اليومي، رسائل الكروب، التصويت، الردود عليك.")
        qs = list(self.eco.quest_progress(pk))
        self._set_card({"kind": "stat", "title": "مهام الأسبوع", "me": True, "note": "مهام",
                        "stats": [(f"{sum(1 for q in qs if q['done'])}/{len(qs)}", "منجزة", True)],
                        "rows": [{"text": q["name"], "value": f"{q['have']}/{q['need']}",
                                  "sub": f"الجائزة {q['reward']} نقطة", "progress": min(1, q["have"] / max(1, q["need"]))}
                                 for q in qs]})
        return "\n".join(lines)

    def _target_amount(self, args):
        user = amount = None
        for a in args:
            if a.startswith("@") or (re.fullmatch(r"[A-Za-z_.][\w.]*", a) and user is None):
                user = a.lstrip("@")
            elif a.isdigit():
                amount = int(a)
        return user, amount

    def c_gift(self, pk, username, args, where):
        user, amount = self._target_amount(args)
        if not user or not amount:
            return "الصيغة: تحويل @يوزر 50"
        dst = self._find(user)
        if not dst:
            return f"ما أعرف @{user} — لازم يكون استخدم البوت قبل."
        ok, key, got = self.eco.transfer(pk, dst, amount)
        c = self.eco.cfg
        msgs = {"self": "ما تقدر تحول لنفسك 😅", "min": f"أقل مبلغ تحويل {c['gift_min']}",
                "new": "التحويل يفتح بعد ما تجمع شوية نشاط (حسابك جديد).",
                "cap": f"وصلت حد التحويل اليومي ({c['gift_daily_cap']}).", "funds": "رصيدك ما يكفي."}
        if not ok:
            return "❌ " + msgs.get(key, "ما تم التحويل")
        self.eco.notice(dst, f"🎁 وصلتك هدية {got} نقطة من @{username or pk}")
        return f"✅ حولت {amount} نقطة لـ @{user} (وصله {got} بعد ضريبة {amount - got}).\n💰 رصيدك: {fmt_n(self.eco.balance(pk))}"

    def c_duel(self, pk, username, args, where):
        if not args:
            d = self.eco.duel_status(pk)
            if not d:
                return ("⚔️ التحدي: تراهن بنقاط ضد شخص، ومن يسوي نشاط أكثر خلال 24 ساعة (يومي، رسائل جودة، تصويت…) "
                        "ياخذ الجائزة.\nالصيغة: تحدي @يوزر 50")
            if d["state"] == "offer":
                return f"⏳ عندك طلب تحدي بانتظار الرد (رهان {d['stake']})."
            return f"⚔️ تحدي شغّال: أنت {d['a_score'] if d['a'] == pk else d['b_score']} مقابل خصمك " \
                   f"{d['b_score'] if d['a'] == pk else d['a_score']}"
        user, amount = self._target_amount(args)
        if not user or not amount:
            return "الصيغة: تحدي @يوزر 50"
        dst = self._find(user)
        if not dst:
            return f"ما أعرف @{user} — لازم يكون استخدم البوت قبل."
        ok, key, did = self.eco.duel_offer(pk, dst, amount)
        c = self.eco.cfg
        msgs = {"self": "ما تتحدى نفسك 😅", "stake": f"الرهان بين {c['duel_min']} و{c['duel_max']}",
                "new_a": "تحتاج شوية نشاط قبل التحدي.", "new_b": "خصمك حسابه جديد (ما عنده نشاط كافي).",
                "busy": "أحدكم عنده تحدي شغّال.", "funds": "رصيدك ما يكفي."}
        if not ok:
            return "❌ " + msgs.get(key, "ما انفتح التحدي")
        self.eco.notice(dst, f"⚔️ @{username or pk} يتحداك على {amount} نقطة!\nارسل: قبول تحدي — أو: رفض تحدي (المهلة {c['duel_offer_minutes']} دقيقة)")
        return (f"⚔️ أرسلت التحدي لـ @{user} (رهانك {amount} محجوز). إذا ما رد خلال "
                f"{c['duel_offer_minutes']} دقيقة ترجع نقاطك.")

    def c_duel_yes(self, pk, username, args, where):
        ok, key, d = self.eco.duel_accept(pk)
        if not ok:
            return "ما عندك طلب تحدي." if key == "none" else "رصيدك ما يكفي لقبول التحدي."
        self.eco.notice(d["a"], "✅ انقبل تحديك! بدأ العد لـ 24 ساعة. شد حيلك 💪")
        return f"⚔️ بدأ التحدي! رهان {d['stake']} لكل واحد، والأنشط خلال {self.eco.cfg['duel_hours']} ساعة يفوز."

    def c_duel_no(self, pk, username, args, where):
        ok, _, d = self.eco.duel_decline(pk)
        return "تم رفض التحدي." if ok else "ما عندك طلب تحدي."

    def c_title(self, pk, username, args, where):
        ok, key, cost = self.eco.set_title(pk, " ".join(args))
        msgs = {"bad": f"اللقب لازم يكون حروف فقط وأقل من {self.eco.cfg['title_max_len']} حرف، بدون @ أو روابط.",
                "rank": "اللقب المميز يفتح من رتبة الفضة 🥈", "same": "هذا لقبك الحالي.",
                "funds": f"رصيدك ما يكفي (السعر {cost})."}
        if not ok:
            return "❌ " + msgs.get(key, "ما انحفظ اللقب")
        return f"🏷 تم! لقبك الجديد: {' '.join(args)}\n(الخصم: {cost} نقطة)"

    def c_invite(self, pk, username, args, where):
        c = self.eco.cfg
        return (f"🤝 كود دعوتك: {self.eco.referral_code(pk)}\n"
                f"خلي صديقك الجديد يرسل للبوت: احالة {self.eco.referral_code(pk)}\n"
                f"لما يسوي {c['referral_days']} أيام «يومي» تاخذ {c['referral_referrer']} وهو ياخذ {c['referral_referee']}.")

    def c_ref(self, pk, username, args, where):
        if not args:
            return "الصيغة: احالة R1a2b3c"
        ok, key = self.eco.use_referral(pk, args[0])
        msgs = {"ok": "✅ انسجلت دعوتك! سوّي «يومي» %d أيام وتوصلكم المكافأة." % self.eco.cfg["referral_days"],
                "bad": "الكود غلط.", "self": "ما تدعي نفسك 😅", "unknown": "الكود مو موجود.",
                "already": "سبق وسجلت كود دعوة.", "old": "كود الدعوة يُقبل بأول 3 أيام من استخدامك للبوت."}
        return msgs[key]

    def c_phelp(self, pk, username, args, where):
        return ("💰 أوامر النقاط:\nنقاطي — رصيدك ورتبتك\nيومي — راتب يومي\nتوب — المتصدرين\nمتجر — الأسعار\n"
                "مهام — مهام الأسبوع\nتحويل @يوزر 50 — هدية (ضريبة 10%)\nتحدي @يوزر 50 — مراهنة نشاط\n"
                "لقبي <نص> — لقب مميز\nدعوة — كود إحالة")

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
