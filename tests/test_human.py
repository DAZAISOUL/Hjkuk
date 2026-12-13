# -*- coding: utf-8 -*-
"""أسلوب بشري: ما ينتهي كل رد بسؤال."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_router import AIRouter, limit_questions as L  # noqa: E402
from igcommon import TONE_GUARD  # noqa: E402
import group_service  # noqa: E402

N = [0]


def ok(c, m=""):
    N[0] += 1
    assert c, m


drop, keep = (lambda: 0.99), (lambda: 0.0)
ok(L("تمام الحمدلله. وانت شخبارك؟", rnd=drop) == "تمام الحمدلله.")
ok(L("تمام الحمدلله. وانت شخبارك؟", rnd=keep) == "تمام الحمدلله. وانت شخبارك؟", "نادراً يبقى")
ok(L("هلا والله. شلونك؟ شنو سويت اليوم؟ 😂", rnd=drop) == "هلا والله.")
ok(L("هلا والله. شلونك؟ شنو سويت اليوم؟ 😂", rnd=keep) == "هلا والله. شلونك؟", "سؤال واحد كحد أقصى")
ok(L("شلونك؟ شنو سويت؟ وشنو اخبارك؟", rnd=drop) == "شلونك؟", "كله أسئلة → أول سؤال")
ok(L("شنو رايك؟", rnd=drop) == "شنو رايك؟", "جملة وحدة ما نلمسها")
ok(L("ليش؟ لأن كذا. تمام", rnd=drop) == "ليش؟ لأن كذا. تمام", "سؤال بالنص يبقى")
ok(L("ههههه صدگ", rnd=drop) == "ههههه صدگ")
ok(L("", rnd=drop) == "")

# عبر الراوتر: يطبق على الردود، وrحمايته للملخصات (humanize=False)
class R:
    status_code = 200

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": "هلا والله. شلونك؟"}]}}]}


class H:
    def post(self, *a, **k):
        return R()


r = AIRouter(keys_text="gemini | AQ.fake", http=H())
r.rng.random = lambda: 0.99
ok(r.ask("هلا") == "هلا والله.")
ok(r.ask("هلا", humanize=False) == "هلا والله. شلونك؟")

ok("لا تنهين ردك بسؤال" in TONE_GUARD and "مثل وحدة من الربع" in TONE_GUARD and "بصيغة المؤنث" in TONE_GUARD)
ok("سؤال متابعة" not in group_service.GroupService.WARMTH)
print(f"{N[0]} checks passed")
