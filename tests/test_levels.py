# -*- coding: utf-8 -*-
"""نظام المستويات 1-100 والرتب: من التفاعل فقط، بدون عملة."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from economy import Economy, LEVEL_MAX, LEVEL_RANKS, xp_for_level  # noqa: E402
from points_ui import PointsUI  # noqa: E402

n = [0, 0]


def check(c, m=""):
    n[0 if c else 1] += 1
    if not c:
        print("FAIL:", m)


e = Economy(sqlite3.connect(":memory:", check_same_thread=False))
xs = [xp_for_level(l) for l in range(1, 101)]
check(xs[0] == 0 and all(a < b for a, b in zip(xs, xs[1:])), "منحنى متزايد")
check(e.level_of(0)["level"] == 1 and e.level_of(10 ** 9)["level"] == LEVEL_MAX and e.level_of(10 ** 9)["max"])
for lv in (2, 10, 50, 100):
    check(e.level_of(xp_for_level(lv))["level"] == lv and e.level_of(xp_for_level(lv) - 1)["level"] == lv - 1, lv)
check(e.rank_of(0)["name"] == "مبتدئ" and e.rank_of(xp_for_level(100))["name"] == "ملك الكروب")
check(e.rank_of(xp_for_level(20))["name"] == "فضة" and e.rank_of(xp_for_level(19))["name"] == "برونز")
check(all(e.price(k, "1") == 0 for k in e.cfg["prices"]), "كل الخدمات مجانية")
check(e.cfg["welcome"] == 0 and e.balance("1") == 0)

# يرتفع من التفاعل + إشعار مستوى جديد + ما فيه تآكل
e.ensure("9", "z")
e._mint("9", "chat", xp_for_level(10), ref="x1")
a = e.account("9")
check(a["level"]["level"] == 10 and a["rank"]["name"] == "برونز", a["level"])
check(any("المستوى 10" in t for _, t in e.pop_notices()), "إشعار ترقية")
e._mint("9", "chat", 5, ref="x2")
check(e.pop_notices() == [], "ما في إشعار بدون ترقية")

ui = PointsUI(e, brand="@b")
out, spec = ui.handle_ex("9", "z", "نقاطي", "dm")
check("مستواك: 10/100" in out and "برونز" in out and spec["stats"][0][0] == "10/100", out)
check(all(ui.handle("9", "z", t, "dm") is None for t in ("تحويل @x 5", "يومي", "تحدي @x 5", "لقبي x", "دعوة", "اقتصاد", "منح @x 5")), "أوامر العملة انحذفت")
out, _ = ui.handle_ex("9", "z", "رتب", "dm")
check(all(r[1] in out for r in LEVEL_RANKS), out)
print(f"{n[0]} checks passed, {n[1]} failed")
sys.exit(1 if n[1] else 0)
