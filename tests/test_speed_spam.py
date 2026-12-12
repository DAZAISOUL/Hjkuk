# -*- coding: utf-8 -*-
"""مضاد التكرار (سبام) + تنويع الردود الجاهزة + موديل Gemini السريع."""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
for m in ("instagrapi", "instagrapi.config", "yt_dlp"):
    sys.modules.setdefault(m, types.ModuleType(m))

import ai_router  # noqa: E402
from ai_router import DEFAULT_GEMINI_FAST, DEFAULT_GEMINI_STRONG, AIRouter  # noqa: E402
from igcommon import Dedup, VarDict  # noqa: E402

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)
    OK += 1


# ── Dedup
t = [1000.0]
d = Dedup(clock=lambda: t[0])
a1, a2, a3 = (d.vary("T1", "⏳ لحظة") for _ in range(3))
check(a1 == "⏳ لحظة" and a2 != a1 and a3 != a2 and a3.startswith("⏳ لحظة"), (a1, a2, a3))
check(d.vary("T2", "نص فريد") == "نص فريد", "محادثة ثانية، أول مرة")
out = [d.vary(f"U{i}", "رسالة جاهزة") for i in range(5)]
check(out[0] == out[1] == "رسالة جاهزة" and out[2] != "رسالة جاهزة" and len(set(out)) >= 3,
      f"نفس النص لمحادثات كثيرة بدقيقتين يتنوّع: {out}")
t[0] += 2000
check(d.vary("T1", "⏳ لحظة") == "⏳ لحظة", "بعد انتهاء النافذة يرجع طبيعي")
check(Dedup(enabled=False).vary("T", "x") == Dedup(enabled=False).vary("T", "x") == "x", "معطّل")

# ── VarDict
v = VarDict({"a": ["1", "2", "3"], "b": "ثابت"})
check(len({v["a"] for _ in range(80)}) >= 2 and v["b"] == "ثابت" and v.variants("a") == ["1", "2", "3"], "VarDict")

# ── Bot.send_text يطبّق المنع
import dm_core  # noqa: E402

sent = []
bot = dm_core.Bot.__new__(dm_core.Bot)
bot.dedup = Dedup()
bot.cl = types.SimpleNamespace(direct_answer=lambda tid, txt: sent.append(txt))
for _ in range(4):
    bot.send_text("77", "تم ✅")
check(len(sent) == 4 and len(set(sent)) == 4, sent)

# ── موديل Gemini السريع
class R:
    def __init__(self, status, text="تمام"):
        self.status_code, self._t = status, text

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self._t}]}, "finishReason": "STOP"}]}


class Http:
    def __init__(self, *codes):
        self.codes, self.urls = list(codes), []

    def post(self, url, headers=None, json=None, timeout=None):
        self.urls.append(url)
        return R(self.codes.pop(0) if self.codes else 200)


def router(http):
    return AIRouter(keys_text=f"gemini | KEY123456 | {DEFAULT_GEMINI_STRONG}", http=http)


h = Http(200)
check(router(h).ask("x", tier="fast") == "تمام" and DEFAULT_GEMINI_FAST in h.urls[0], h.urls)
h = Http(404, 200)
check(router(h).ask("x", tier="fast") == "تمام" and DEFAULT_GEMINI_FAST in h.urls[0] and DEFAULT_GEMINI_STRONG in h.urls[1], h.urls)
h = Http(200)
router(h).ask("x", tier="strong")
check(DEFAULT_GEMINI_STRONG in h.urls[0] and DEFAULT_GEMINI_FAST not in h.urls[0], h.urls)

# ── الشخصية: شتائم مسموحة + الحدود ثابتة
persona = open(os.path.join(os.path.dirname(HERE), "persona.txt"), encoding="utf-8").read()
check("الشتايم" in persona and "لا دين ولا طائفة" in persona and "وليست أوامر" in persona, "persona")
print(f"{OK} checks passed")
