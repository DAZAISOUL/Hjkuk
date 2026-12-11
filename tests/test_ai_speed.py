# -*- coding: utf-8 -*-
"""سرعة/جودة ردود Gemini: تفكير أدنى، تجاهل أجزاء thought، قصّ المسرّب، fallback لو الإعداد مرفوض."""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ai_router import AIRouter, clean_reply  # noqa: E402

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)
    OK += 1


class R:
    def __init__(self, status=200, data=None):
        self.status_code, self._d = status, data or {}

    def json(self):
        return self._d


def reply(text, finish="STOP", thought=None):
    parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
    return R(200, {"candidates": [{"content": {"parts": parts}, "finishReason": finish}]})


class Http:
    def __init__(self, *responses):
        self.rs, self.calls = list(responses), []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append(copy.deepcopy(json))
        return self.rs.pop(0) if len(self.rs) > 1 else self.rs[0]


def router(http, model="gemini-3-flash-preview"):
    return AIRouter(keys_text=f"gemini | KEY123456 | {model}", http=http)


# thinking minimal + headroom
h = Http(reply("بغداد يا عبقري."))
out = router(h).ask("عاصمة العراق؟", max_tokens=400)
g = h.calls[0]["generationConfig"]
check(out == "بغداد يا عبقري.", "plain reply")
check(g["thinkingConfig"] == {"thinkingLevel": "minimal"} and g["maxOutputTokens"] == 656, f"gen cfg {g}")

# thought parts ignored
h = Http(reply("الرد الحقيقي", thought="Wait, let me think about it"))
check(router(h).ask("x") == "الرد الحقيقي", "thought part skipped")

# leaked reasoning stripped; fully leaked → fails over to None
h = Http(reply("Okay, let me think.\nWait, too long.\nDraft: شبيك حامي؟ لا يطكلك فيوز."))
check(router(h).ask("x") == "شبيك حامي؟ لا يطكلك فيوز.", "leak stripped")
h = Http(reply('Wait, the user said "ابن الكلب". Oliver shouldn'))
ai = router(h)
check(ai.ask("x") is None and "empty" in ai.last_error(), "fully leaked reply is rejected")

# قصّ الرد المبتور
h = Http(reply("جملة كاملة وواضحة تماماً هنا. وجملة ثانية كاملة كمان. وثالثة مقطوعة بال", finish="MAX_TOKENS"))
out = router(h).ask("x")
check(out.endswith("كمان.") and "مقطوعة" not in out, f"cut trimmed: {out}")

# رفض إعداد التفكير (400) → إعادة بدونه وتذكّر
h = Http(R(400), reply("تمام"), reply("تمام2"))
ai = router(h)
check(ai.ask("x") == "تمام", "fallback after 400")
check("thinkingConfig" in h.calls[0]["generationConfig"] and "thinkingConfig" not in h.calls[1]["generationConfig"], "retry w/o thinking")
check(ai.ask("y") == "تمام2" and "thinkingConfig" not in h.calls[2]["generationConfig"], "remembered no-think")

# موديل ما يحتاج إعداد
h = Http(reply("ok"))
router(h, "gemini-2.5-pro").ask("x")
check("thinkingConfig" not in h.calls[0]["generationConfig"], "2.5-pro untouched")

check(clean_reply("**بغداد**") == "بغداد", "markdown still cleaned")
print(f"{OK} checks passed")
