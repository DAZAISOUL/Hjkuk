import os
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ai_router  # noqa: E402
from ai_router import AIRouter, scrub  # noqa: E402
from botmemory import Memory  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._d = status, data or {}
        self.text = str(data)

    def json(self):
        return self._d


class FakeHttp:
    def __init__(self, script):
        self.script, self.calls = script, []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append((url, headers or {}, json))
        r = self.script(url, headers or {}, json)
        if isinstance(r, Exception):
            raise r
        return r


def gem_ok(text):
    return Resp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


def oa_ok(text):
    return Resp(200, {"choices": [{"message": {"content": text}}]})


class AITests(unittest.TestCase):
    def test_sources(self):
        txt = "# c\ngemini | KEY1KEY1 | | | fast\ngroq | KEY2KEY2 | llama | https://x/v1 | fast\nbad line\n"
        env = {"AI_KEYS": "gemini | KEY3KEY3 ;; ", "GEMINI_API_KEY": "KEY4KEY4", "OPENAI_API_KEY": "KEY5KEY5"}
        env["AI_KEYS"] = "gemini | KEY3KEY3 | m3 | | strong;;groq | KEY6KEY6 | l | https://y/v1 | fast"
        r = AIRouter(keys_text=txt, env=env)
        keys = [p.key for p in r.providers]
        self.assertEqual(keys, ["KEY1KEY1", "KEY2KEY2", "KEY3KEY3", "KEY6KEY6", "KEY4KEY4", "KEY5KEY5"])
        ok(r.available())
        ok(r.providers[0].model == ai_router.DEFAULT_GEMINI_FAST)
        ok(r.providers[4].model == ai_router.DEFAULT_GEMINI_STRONG)
        ok(r.providers[5].base_url == ai_router.DEFAULT_OPENAI_BASE)
        ok(not AIRouter(env={}).available())
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "k.txt")
            open(p, "w", encoding="utf-8").write("gemini | FILEKEY1 | | | strong\n")
            ok(AIRouter(keys_path=p).providers[0].key == "FILEKEY1")

    def test_gemini_header_not_url(self):
        h = FakeHttp(lambda u, hd, j: gem_ok("**هلا** بيك"))
        r = AIRouter(keys_text="gemini | SECRETKEY123 | m | | strong", http=h)
        out = r.ask("سلام", system="s", history=[{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}])
        ok(out == "هلا بيك", out)
        url, hd, body = h.calls[0]
        ok("SECRETKEY123" not in url and "key=" not in url)
        ok(hd.get("x-goog-api-key") == "SECRETKEY123")
        ok([c["role"] for c in body["contents"]] == ["user", "model", "user"])
        ok(body["systemInstruction"]["parts"][0]["text"] == "s")

    def test_scrub_and_no_raise(self):
        def boom(u, h, j):
            return RuntimeError("fail https://g/x?key=SECRETKEY123&a=1 Bearer abcdefgh12345 SECRETKEY123")
        r = AIRouter(keys_text="gemini | SECRETKEY123 | m | | strong", http=FakeHttp(boom))
        ok(r.ask("x") is None)
        e = r.last_error()
        ok("SECRETKEY123" not in e and "abcdefgh12345" not in e, e)
        ok("SECRET" not in scrub("u?key=AIzaSyABCDEFGHIJKLMNOPQRSTUV"))
        ok(AIRouter(http=FakeHttp(boom)).ask("x") is None)

    def test_fallback_and_cooldown(self):
        t = [1000.0]
        state = {"gem": 429}

        def script(url, hd, j):
            if "generativelanguage" in url:
                return Resp(state["gem"], {}) if state["gem"] != 200 else gem_ok("من جيميني")
            return oa_ok("من groq")
        h = FakeHttp(script)
        r = AIRouter(keys_text="gemini | GKEYGKEY | m | | strong\ngroq | QKEYQKEY | l | https://q/v1 | fast",
                     http=h, clock=lambda: t[0])
        ok(r.ask("a") == "من groq")
        n = len(h.calls)
        ok(r.ask("b") == "من groq")
        # جيميني بكولداون: يجرب groq أولاً (أو يتخطى جيميني) → طلب واحد فقط
        ok(len(h.calls) - n == 1, h.calls[n:])
        t[0] += 400
        state["gem"] = 200
        ok(r.ask("c") == "من جيميني")
        # tier=fast يفضّل groq
        ok(r.ask("d", tier="fast") == "من groq")
        ok(h.calls[-1][0].startswith("https://q/v1"))
        ok(r.last_error() == "")

    def test_empty_reply_marks_fail(self):
        r = AIRouter(keys_text="groq | QKEYQKEY | l | https://q/v1 | fast", http=FakeHttp(lambda u, h, j: oa_ok("  ")))
        ok(r.ask("x") is None and "empty" in r.last_error())


class MemTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.m = Memory(self.db, threading.RLock(), clock=lambda: 5.0)

    def test_alias_facts(self):
        m = self.m
        ok(m.add_alias(1, "ابو علي") and m.get_alias("1") == "ابو علي")
        ok(m.add_alias("1", "الزعيم") and m.get_alias(1) == "الزعيم")
        ok(not m.add_alias("", "x") and not m.add_alias("2", "  "))
        m.add_alias("2", "ب")
        ok(len(m.get_aliases()) == 2 and m.get_alias("9") is None)
        ok(m.remember_group("t", "الكروب يحب كرة القدم") and m.remember_group("t", "الكروب يحب كرة القدم"))
        ok(m.get_facts("t") == ["الكروب يحب كرة القدم"])
        ok(not m.remember_group("t", "  "))

    def test_digest(self):
        m = self.m
        for i in range(70):
            self.db.execute("INSERT INTO g_messages(item_id,thread_id,user_id,username,text,ts,is_bot) VALUES(?,?,?,?,?,?,0)",
                            (f"i{i}", "t", "77", "ali", f"رسالة {i}", float(i)))
        self.db.commit()
        ok(m.digest("t", lambda p, s: "x", min_new=100) is False)
        calls = []

        def ask(p, s):
            calls.append(p)
            return "FACT: الكروب عراقي\nALIAS: @ali = ابو الشباب\nlا"
        ok(m.digest("t", ask, min_new=60) is True)
        ok(m.get_alias("77") == "ابو الشباب" and "الكروب عراقي" in m.get_facts("t"))
        ok(m.digest("t", ask, min_new=60) is False and len(calls) == 1)
        ok(m.digest("t", lambda p, s: None, min_new=0) is False)


if __name__ == "__main__":
    res = unittest.TextTestRunner(verbosity=0).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    if not res.wasSuccessful():
        sys.exit(1)
    print(f"{CHECKS[0]} checks passed")
