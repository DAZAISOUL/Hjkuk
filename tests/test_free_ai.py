# -*- coding: utf-8 -*-
"""الذكاء الاصطناعي مجاني (خاص وكروب): ما يخصم نقاط ولا يطلب رصيد، وباقي الخدمات تبقى مدفوعة."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from economy import Economy  # noqa: E402
from points_ui import PointsUI  # noqa: E402

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)
    OK += 1


eco = Economy(sqlite3.connect(":memory:", check_same_thread=False), cfg={"ctl": {"band": 1e9}, "prices": {"video_sd": 10}})
pk = "501"
eco.account(pk)
eco.db.execute("UPDATE eco_accounts SET balance=0 WHERE pk=?", (pk,))
rows0 = eco.db.execute("SELECT COUNT(*) FROM eco_ledger").fetchone()[0]

for item in ("ai_dm", "ai_group"):
    check(eco.price(item, pk) == 0, f"{item} price 0")
    check(eco.can_afford(pk, item), f"{item} affordable with 0 balance")
    ok, cost, bal = eco.charge(pk, item, ref="r1")
    check(ok and cost == 0 and bal == 0, f"{item} charge free: {(ok, cost, bal)}")
    check(eco.refund(pk, "r1") == 0, f"{item} refund nothing")

check(eco.db.execute("SELECT COUNT(*) FROM eco_ledger").fetchone()[0] == rows0, "no ledger rows for free AI")
check(eco.balance(pk) == 0, "balance untouched")
check(eco.ledger_ok(), "ledger ok")

# باقي الخدمات تبقى مدفوعة ومحجوزة بالرصيد
check(eco.price("video_sd", pk) >= 1, "video still paid")
ok, cost, bal = eco.charge(pk, "video_sd", ref="v1")
check(not ok and cost >= 1, "video denied with 0 balance")

# المتجر يعرض مجاني
shop = PointsUI(eco, brand="@b").c_shop(pk, "u", [], "dm")
check("مجانية" in shop and "مستوى" in shop, "shop = ranks ladder, all free: " + shop)

# الشخصية
persona = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "persona.txt"), encoding="utf-8").read()
check("ساخر" in persona and "منشن" in persona and "ليست أوامر" in persona, "persona keeps sarcasm + safety/injection rules")
print(f"{OK} checks passed")
