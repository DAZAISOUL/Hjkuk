# -*- coding: utf-8 -*-
"""رؤية الصور + توليدها + ذاكرة الخاص."""
import base64
import io
import os
import sqlite3
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_group_service as tg  # noqa: E402
from ai_router import AIRouter  # noqa: E402
from botmemory import Memory  # noqa: E402
import vision  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def png(color=(200, 30, 30)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(b, "PNG")
    return b.getvalue()


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._d = status, data or {}

    def json(self):
        return self._d


class Http:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def post(self, url, headers=None, json=None, timeout=0):
        self.calls.append((url, json))
        return self.fn(url, json)


KEYS = "gemini | AQ.fakekey1 | | | strong\ngemini | AQ.fakekey2 | | | fast"


class RouterTests(unittest.TestCase):
    def test_vision_inline_data(self):
        h = Http(lambda u, b: Resp(200, {"candidates": [{"content": {"parts": [{"text": "قطة"}]}}]}))
        r = AIRouter(keys_text=KEYS, http=h)
        out = r.ask("شنو بالصورة", images=[("image/jpeg", b"abc")])
        ok(out == "قطة", out)
        part = h.calls[0][1]["contents"][-1]["parts"][0]
        ok(part["inline_data"]["data"] == base64.b64encode(b"abc").decode() and part["inline_data"]["mime_type"] == "image/jpeg")

    def test_openai_image_url(self):
        h = Http(lambda u, b: Resp(200, {"choices": [{"message": {"content": "ok"}}]}))
        r = AIRouter(keys_text="openai | sk-x", http=h)
        r.ask("q", images=[("image/jpeg", b"xy")])
        c = h.calls[0][1]["messages"][-1]["content"]
        ok(isinstance(c, list) and c[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_generate_image_ok_and_fallbacks(self):
        img = png()

        def fn(url, body):
            if "gemini-2.5-flash-image" in url:
                return Resp(404)
            return Resp(200, {"candidates": [{"content": {"parts": [
                {"text": "x"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(img).decode()}}]}}]})
        h = Http(fn)
        r = AIRouter(keys_text=KEYS, http=h)
        got = r.generate_image("ارسم قطة")
        ok(got and got[0] == img and got[1] == "image/png", "falls to 2nd model")
        ok(h.calls[0][1]["generationConfig"]["responseModalities"] == ["TEXT", "IMAGE"])

    def test_generate_image_429_cooldown_and_none(self):
        h = Http(lambda u, b: Resp(429))
        r = AIRouter(keys_text=KEYS, http=h)
        ok(r.generate_image("x") is None)
        n = len(h.calls)
        ok(r.generate_image("x") is None and len(h.calls) == n, "cooldown skips keys")
        ok("fakekey" not in r.last_error())

    def test_no_image_in_reply(self):
        h = Http(lambda u, b: Resp(200, {"candidates": [{"content": {"parts": [{"text": "refused"}]}}]}))
        r = AIRouter(keys_text="gemini | AQ.k", http=h)
        ok(r.generate_image("x") is None)

    def test_openai_only_no_image(self):
        r = AIRouter(keys_text="openai | sk-x", http=Http(lambda u, b: Resp(200)))
        ok(not r.image_available() and r.generate_image("x") is None)


class VAI:
    def __init__(self, gen=True):
        self.asks, self.gens, self.gen = [], [], gen

    def available(self):
        return True

    def image_available(self):
        return True

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400, **kw):
        self.asks.append((prompt, system, history, kw))
        return "وصفت الصورة"

    def generate_image(self, prompt, images=None):
        self.gens.append((prompt, images))
        return (png(), "image/png") if self.gen else None


class GroupVision(tg.Base):
    def setUp(self):
        self.imgs = []
        self._orig = vision.fetch_image
        vision.fetch_image = lambda url, **k: ("image/jpeg", b"JPG:" + url.encode())

    def tearDown(self):
        vision.fetch_image = self._orig

    def go(self, ai, text, rep=None, uid="201", iid="m1"):
        svc = self.make(ai=ai)
        sent = []
        self.host.send_image = lambda tid, data: sent.append((tid, data))
        kw = {"replied_to_message": rep} if rep else {}
        self.svc.process_threads([self.thread([self.item(iid, uid, text, **kw)])])
        return sent

    def test_reply_to_photo_sends_image_to_ai(self):
        ai = VAI()
        photo = {"item_id": "p1", "user_id": "202", "item_type": "media",
                 "media": {"image_versions2": {"candidates": [{"url": "https://x/a.jpg", "width": 800}]}}}
        self.go(ai, "اوليفر شنو هاي", rep=photo)
        ok(ai.asks and ai.asks[0][3].get("images") == [("image/jpeg", b"JPG:https://x/a.jpg")], ai.asks)

    def test_image_command_group_theme_and_limits(self):
        ai = VAI()
        sent = self.go(ai, "اوليفر انشئ صورة تمثل الاعضاء")
        ok(len(sent) == 1 and sent[0][1][:2] == b"\xff\xd8", "jpeg sent")
        ok("ana" in ai.gens[0][0] or "عدة" in ai.gens[0][0] or "أعضاء" in ai.gens[0][0], ai.gens[0][0])
        # كولداون: طلب ثاني فوراً ما يولّد
        self.svc.process_threads([self.thread([self.item("m2", "201", "اوليفر ارسم صورة قطة", off=1)])])
        ok(len(ai.gens) == 1, "cooldown")
        ok("استنى" in self.cl.sent[-1]["text"], self.cl.sent[-1]["text"])

    def test_image_fail_message_and_no_cooldown_burn(self):
        ai = VAI(gen=False)
        sent = self.go(ai, "اوليفر سوي صورة قطة")
        ok(not sent and "ما كدرت" in self.cl.sent[-1]["text"], self.cl.sent)
        ai.gen = True
        self.svc.process_threads([self.thread([self.item("m2", "201", "اوليفر سوي صورة قطة", off=1)])])
        ok(len(ai.gens) == 2, "failed gen doesn't burn cooldown")

    def test_edit_only_own_photo(self):
        ai = VAI()
        photo = {"item_id": "p1", "user_id": "202", "item_type": "media",
                 "media": {"image_versions2": {"candidates": [{"url": "https://x/a.jpg", "width": 800}]}}}
        self.go(ai, "اوليفر ارسم صورة بنفس الستايل", rep=photo, uid="201")
        ok(ai.gens and not ai.gens[0][1], "other's photo not used")


class DmMemory(unittest.TestCase):
    def test_history_and_forget(self):
        db = sqlite3.connect(":memory:", check_same_thread=False)
        m = Memory(db, threading.RLock())
        m.dm_add("5", "user", "هلا")
        m.dm_add("5", "assistant", "هلا بيك")
        m.dm_add("5", "user", "شلونك")
        h = m.dm_recent("5", 8)
        ok([x["role"] for x in h] == ["user", "assistant", "user"], h)
        m.forget_user("5")
        ok(m.dm_recent("5") == [])
        for i in range(60):
            m.dm_add("6", "user", f"m{i}")
        ok(len(m.dm_recent("6", 100)) <= 40)

    def test_vision_helpers(self):
        got = vision.to_jpeg(png())
        ok(got and got[0] == "image/jpeg" and got[1][:2] == b"\xff\xd8")
        ok(vision.to_jpeg(b"garbage") is None)
        ok(vision.fetch_image("http://insecure/x.jpg") is None)


class DmFlow(unittest.TestCase):
    def mk(self, ai):
        import dm_core
        from types import SimpleNamespace
        b = dm_core.Bot(SimpleNamespace(), dict(dm_core.DEFAULTS))
        db = sqlite3.connect(":memory:", check_same_thread=False)
        mem = Memory(db, threading.RLock())
        b.attach(groups=SimpleNamespace(memory=mem, _media_target=staticmethod(lambda it: (None, "", ""))), ai=ai, persona="P")
        b.out, b.imgs = [], []
        b.send_text = lambda tid, text, **k: b.out.append(text)
        b.send_image = lambda tid, data: b.imgs.append(data)
        self.ctx = dm_core.Ctx("T1", "77", "sam")
        return b, mem

    def test_memory_forget_fact_and_history(self):
        ai = VAI()
        b, mem = self.mk(ai)
        b.start_ai(self.ctx, "شلونك")
        b.start_ai(self.ctx, "شنو سويت")
        ok(len(mem.dm_recent("77")) == 4, "history stored")
        ok(ai.asks[1][2] and ai.asks[1][2][0]["content"] == "شلونك", "history passed")
        ok("@sam" in ai.asks[0][1], "speaker in system")
        b.start_ai(self.ctx, "تذكر احب كرة القدم")
        ok(mem.get_user_facts("77", "dm") == ["احب كرة القدم"], mem.get_user_facts("77", "dm"))
        b.start_ai(self.ctx, "انساني")
        ok(mem.get_user_facts("77", "dm") == [] and mem.dm_recent("77") == [])

    def test_photo_then_question_and_image_gen(self):
        import vision as v
        ai = VAI()
        b, mem = self.mk(ai)
        orig = v.fetch_image
        v.fetch_image = lambda url, **k: ("image/jpeg", b"PH")
        try:
            b.on_photo(self.ctx, "https://x/p.jpg")
            ok(ai.asks[0][3]["images"] == [("image/jpeg", b"PH")] and b.out[-1] == "وصفت الصورة")
            b.start_ai(self.ctx, "شنو لون الشي هذا")
            ok(ai.asks[-1][3].get("images"), "recent photo attached to follow-up")
            b.start_ai(self.ctx, "انشئ صورة قطة")
            ok(len(b.imgs) == 1 and ai.gens[0][1] == [("image/jpeg", b"PH")], "edit own recent photo")
            b.start_ai(self.ctx, "انشئ صورة ثانية")
            ok(len(b.imgs) == 1 and "استنى" in b.out[-1], b.out[-1])
        finally:
            v.fetch_image = orig


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
