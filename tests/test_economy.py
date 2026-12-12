# -*- coding: utf-8 -*-
import math
import os
import random
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from economy import Economy  # noqa: E402

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)
    OK += 1


class Clock:
    def __init__(self, t=1_800_000_000 - 1_800_000_000 % 86400 + 86400 * 3):   # بداية يوم بغداد تقريباً
        self.t = float(t) - 10800 + 3600

    def __call__(self):
        return self.t

    def adv(self, s):
        self.t += s


def mk(cfg=None, owner=(), ctl=False):
    from economy import LEGACY_CURRENCY_CFG, _merge
    cfg = _merge(LEGACY_CURRENCY_CFG, cfg)
    if not ctl:
        cfg["ctl"] = dict(cfg.get("ctl") or {}, band=1e9)
    db = sqlite3.connect(":memory:", check_same_thread=False)
    clk = Clock()
    return Economy(db, clock=clk, cfg=cfg, owner_pks=owner), clk


def basics():
    e, clk = mk()
    check(e.grant_welcome("1", "ali") == 100, "welcome")
    check(e.grant_welcome("1") == 0, "welcome once")
    r = e.checkin("1")
    check(r["ok"] and r["amount"] == 30 and r["streak"] == 1, "checkin1")
    check(not e.checkin("1")["ok"], "checkin twice same day")
    clk.adv(86400)
    r = e.checkin("1")
    check(r["streak"] == 2 and r["amount"] == 35, "streak 2")
    for i in range(5):
        clk.adv(86400)
        r = e.checkin("1")
    check(r["streak"] == 7 and r["bonus"] == 50, "week bonus at 7")
    clk.adv(3 * 86400)
    check(e.checkin("1")["streak"] == 1, "streak reset")
    # شراء
    bal = e.balance("1")
    ok, cost, after = e.charge("1", "video_hd", ref="r1")
    check(ok and cost == 16 and after == bal - 16, "charge")
    ok2, cost2, after2 = e.charge("1", "video_hd", ref="r1")
    check(ok2 and after2 == after, "idempotent charge")
    check(e.refund("1", "r1") == 16 and e.balance("1") == bal, "refund")
    check(e.refund("1", "r1") == 0, "refund once")
    ok, cost, _ = e.charge("2", "video_fhd")
    check(not ok and cost == 24, "insufficient")
    check(e.ledger_ok(), "ledger invariant basics")
    # مالك مجاني
    e2, _ = mk(owner=("9",))
    ok, cost, _ = e2.charge("9", "video_fhd")
    check(ok and cost == 0, "owner free")


def earning_rules():
    e, clk = mk()
    e.grant_welcome("1", "a"); e.grant_welcome("2", "b")
    txt = "هذا نص طويل كفاية للحصول على نقاط"
    check(e.earn_chat("1", "a", txt, "t", "m1") == 2, "chat earns")
    check(e.earn_chat("1", "a", txt + " ثاني", "t", "m2") == 0, "cooldown")
    clk.adv(60)
    check(e.earn_chat("1", "a", txt, "t", "m3") == 0, "duplicate text")
    check(e.earn_chat("1", "a", "قصير", "t", "m4") == 0, "short")
    check(e.earn_chat("1", "a", "اوليفر شنو رأيك بالموضوع هذا كله", "t", "m5") == 0, "command not earning")
    check(e.earn_chat("1", "a", "http://spam.example.com رابط طويل جداً جداً هنا", "t", "m6") == 0, "url")
    got = 0
    for i in range(60):
        clk.adv(50)
        got += e.earn_chat("2", "b", "رسالة رقم %d فيها كلام مختلف كفاية للجودة" % i, "t", "x%d" % i)
    check(got == 60, "daily chat cap %d" % got)
    check(e.earn_reply("1", "1", "r0") == 0, "self reply")
    n = sum(e.earn_reply("1", "2", "r%d" % i) for i in range(1, 6))
    check(n == 6, "pair cap 3 replies -> 6 pts (%d)" % n)
    check(e.earn_vote("1", "p1") == 8 and e.earn_vote("1", "p1") == 0, "vote once per poll")
    sums = sum(e.earn_vote("1", "pp%d" % i) for i in range(10))
    check(sums == 8 * 4, "vote cap 5/day (%d)" % sums)
    check(e.earn_vote_alignment("1", "p1") == 4, "alignment")
    check(e.ledger_ok(), "ledger invariant earning")


def social():
    e, clk = mk()
    for p in "123":
        e.grant_welcome(p, "u" + p)
        e.admin_grant(p, 400)
    check(e.transfer("1", "2", 50)[:2] == (False, "new"), "new accounts cannot gift")
    for p in "123":
        for i in range(4):          # نشاط يرفع الدرجة فوق 100
            clk.adv(86400); e.checkin(p)
    ok, msg, got = e.transfer("1", "2", 100)
    check(ok and got == 90, "gift tax 10%")
    check(e.transfer("1", "2", 5)[1] == "min", "gift min")
    check(e.transfer("1", "2", 250)[1] == "cap", "gift daily cap")
    check(e.transfer("1", "1", 50)[1] == "self", "gift self")
    # تحدي
    ok, m, did = e.duel_offer("1", "2", 100)
    check(ok, "duel offer %s" % m)
    check(not e.duel_offer("3", "2", 50)[0], "busy")
    ok, m, d = e.duel_accept("2")
    check(ok, "accept")
    [e.earn_vote("1", "dv%d" % i) for i in range(4)]
    clk.adv(25 * 3600)
    e.maintenance()
    check(e.duel_status("1") is None, "duel done")
    n1 = e.pop_notices(10)
    check(any("فزت" in t for p, t in n1 if p == "1"), "winner notice")
    check(any("خسرت" in t for p, t in n1 if p == "2"), "loser notice")
    # رفض + انتهاء مهلة
    b = e.balance("3")
    ok, _, _ = e.duel_offer("3", "1", 50)
    check(ok and e.balance("3") == b - 50, "escrow")
    clk.adv(16 * 60)
    e.maintenance()
    check(e.balance("3") == b, "offer expired refund")
    # لقب
    check(e.set_title("3", "ملك الكروب")[1] == "rank", "title needs rank")
    e.db.execute("UPDATE eco_accounts SET score=2000 WHERE pk='3'")
    ok, m, cost = e.set_title("3", "ملك الكروب")
    check(ok and cost == 250, "title first")
    check(e.set_title("3", "@x")[1] == "bad", "title bad chars")
    # مهام
    e.admin_grant("1", 0)
    check(e.ledger_ok(), "ledger invariant social")


def leaderboard_prizes():
    e, clk = mk()
    for i, p in enumerate("abc"):
        e.grant_welcome(p, p)
    day0 = e._day()
    # نمشي لنهاية الأسبوع
    while e.week_of(e._day()) == e.week_of(day0):
        for i, p in enumerate("abc"):
            if i < 2:
                e.checkin(p)
        clk.adv(86400)
    e.maintenance()
    notes = e.pop_notices(50)
    check(any("المركز 1" in t for _, t in notes), "weekly prize notice")
    check(e.ledger_ok(), "ledger invariant prizes")
    lb = e.leaderboard("all", 5)
    check(len(lb) >= 2 and lb[0]["score"] >= lb[1]["score"], "leaderboard order")


def referral():
    e, clk = mk()
    e.grant_welcome("10", "ref")
    e.grant_welcome("20", "new")
    code = e.referral_code("10")
    check(e.use_referral("20", code) == (True, "ok"), "use ref")
    check(e.use_referral("20", code)[1] == "already", "ref once")
    b10 = e.balance("10")
    for _ in range(3):
        e.checkin("20"); clk.adv(86400)
    check(e.balance("10") >= b10 + 80, "referrer rewarded")
    check(e.ledger_ok(), "ledger referral")


def simulate(days=120, n=80, seed=7, shock=None):
    """محاكاة سكان: أنشطة مختلفة + طلب تحميل يتأثر بالسعر. نتأكد أن المُنتَج/المحروق يقترب من 1."""
    rnd = random.Random(seed)
    e, clk = mk(ctl=True)
    users = []
    for i in range(n):
        users.append({"pk": str(1000 + i),
                      "act": rnd.choice([0.2, 0.5, 0.9]),            # احتمال النشاط اليومي
                      "chat": rnd.choice([0, 5, 20, 40]),            # رسائل جودة يومياً
                      "demand": rnd.choice([0.3, 1, 2, 4, 8]),       # طلبات تحميل يومية
                      "hoard": rnd.random() < 0.25})                 # يبخل ويجمّع
    for u in users:
        e.grant_welcome(u["pk"], "u" + u["pk"])
    ratios = []
    for day in range(days):
        if shock and day == shock[0]:
            for u in users:
                u["demand"] *= shock[1]
        for u in users:
            if rnd.random() > u["act"]:
                continue
            e.checkin(u["pk"])
            for j in range(u["chat"]):
                clk.adv(50)
                e.earn_chat(u["pk"], "u", "رسالة %d يوم %d من %s فيها كلام كفاية" % (j, day, u["pk"]), "t", "m%d_%d_%s" % (j, day, u["pk"]))
            for j in range(rnd.randint(0, 3)):
                e.earn_vote(u["pk"], "p%d_%d" % (day, j))
            price_factor = (e.price("video_sd") / 10.0) ** -0.6
            want = int(round(u["demand"] * price_factor * (0.3 if u["hoard"] else 1.0)))
            for j in range(want):
                e.charge(u["pk"], rnd.choice(["video_sd", "video_hd", "video_fhd", "story", "ig_info"]),
                         ref="d%d_%s_%d" % (day, u["pk"], j))
        clk.adv(86400 - 50 * 400)
        e.maintenance()
        if day % 7 == 6:
            ratios.append(e.dashboard())
    check(e.ledger_ok(), "ledger invariant sim")
    return e, ratios


def main():
    basics(); earning_rules(); social(); leaderboard_prizes(); referral()
    e, rs = simulate()
    tail = rs[-6:]
    print("sim ratios:", [r["ratio"] for r in rs])
    print("sim m_earn/m_price/decay:", [(r["m_earn"], r["m_price"], r["decay"]) for r in rs][-4:])
    print("sim deny:", [r["deny_rate"] for r in rs][-4:], "top10:", tail[-1]["top10_share"])
    avg = sum(r["ratio"] for r in tail) / len(tail)
    check(0.85 <= avg <= 1.15, "balanced ratio avg last weeks %.3f" % avg)
    check(all(0.6 <= r["m_earn"] <= 1.4 and 0.8 <= r["m_price"] <= 1.6 for r in rs), "multipliers bounded")
    # صدمة طلب: الطلب يتضاعف 3 مرات
    e2, rs2 = simulate(days=140, shock=(50, 3.0))
    avg2 = sum(r["ratio"] for r in rs2[-4:]) / 4
    print("shock ratios:", [r["ratio"] for r in rs2])
    check(0.8 <= avg2 <= 1.2, "recovers after demand shock %.3f" % avg2)
    print("%d checks passed" % OK)


if __name__ == "__main__":
    main()
