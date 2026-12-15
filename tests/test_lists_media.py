# -*- coding: utf-8 -*-
"""قوائم متابعين كبيرة + «يتابعهم وما يتابعونه»، تنسيق عربي/انجليزي، ميديا (صورة/فيديو بدون تكرار)، سجل بدون ضجيج."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import dm_core  # noqa: E402
import test_follow_cards as tf  # noqa: E402
from test_group_service import DestinationTests  # noqa: E402

CHECKS = [0]


def ok(c, msg=""):
    CHECKS[0] += 1
    assert c, msg


def users(n, prefix, start=0):
    return [{"pk": str(start + i), "username": f"{prefix}{i}", "full_name": f"N{i}", "profile_pic_url": "",
             "is_private": False} for i in range(n)]


class FakeBot(dm_core.Bot):
    rank_token = "r"

    def __init__(self, followers, following):
        self.cfg = dict(dm_core.DEFAULTS)
        self._flcache, self.eco = {}, None
        self.data = {"followers": followers, "following": following}
        self.calls, self.sent = 0, []

    PAGE = 200

    def api(self, path, params=None):
        self.calls += 1
        kind = path.rstrip("/").split("/")[-1]
        rows, mx = self.data[kind], int((params or {}).get("max_id") or 0)
        q = ((params or {}).get("query") or "").lower()
        if q:
            return {"users": [dict(u) for u in rows if q in u["username"].lower()], "next_max_id": ""}
        page = rows[mx: mx + self.PAGE]
        return {"users": [{"pk": u["pk"], "username": u["username"], "full_name": u["full_name"],
                           "is_private": u["is_private"]} for u in page],
                "next_max_id": str(mx + self.PAGE) if mx + self.PAGE < len(rows) else ""}

    def can_pay(self, c, k):
        return True

    def send_text(self, thread_id, text, limit=450):
        self.sent.append((text, limit))


C = dm_core.Ctx("T1", "9", "me")
D = {"pk": "55", "username": "target", "private": False}


class ListTests(unittest.TestCase):
    def setUp(self):
        dm_core.time.sleep = lambda s: None

    def test_paginates_and_honours_count(self):
        b = FakeBot([], users(450, "f"))
        b.ig_unfollowers(C, D)
        txt = b.sent[-1][0]
        ok("— 150 من 450" in txt and "@f149" in txt and "@f150" not in txt and "1 300" in txt, txt[:160] + txt[-80:])
        ok(b.sent[-1][1] == 900, "قوائم كبيرة بدون تقطيع كل 450")
        b.ig_unfollowers(C, D, 400)
        ok("400 من 450" in b.sent[-1][0], b.sent[-1][0][:100])

    def test_short_pages_not_truncated(self):
        """السبب الأصلي: صفحات انستا أقل من 150 كانت تقطع القائمة بصمت."""
        fing = users(300, "u")
        fers = fing[:]                                   # الكل يتابعه
        class Small(FakeBot):
            PAGE = 40
        b = Small(fers, fing)
        got, done = b.fetch_follow_ex("55", "followers", 3000)
        ok(len(got) == 300 and done, (len(got), done))
        b.ig_unfollowers(C, D)
        ok("✅ كل اللي يتابعهم" in b.sent[-1][0] and "قارنت القائمتين" in b.sent[-1][0], b.sent[-1][0])

    def test_truncated_followers_verified_individually(self):
        fing = users(30, "u")
        fers = fing[:20]                                 # 20 يتابعونه فعلاً، 10 لا
        class Cut(FakeBot):
            def api(self, path, params=None):
                if path.endswith("followers/") and not (params or {}).get("query") and not (params or {}).get("max_id"):
                    r = super().api(path, params)
                    r["users"] = r["users"][:5]          # أول صفحة بس + مؤشر صفحة ثانية مقطوع
                    r["next_max_id"] = "x"
                    return r
                if (params or {}).get("max_id") == "x":
                    raise RuntimeError("boom")
                return super().api(path, params)
        b = Cut(fers, fing)
        b.ig_unfollowers(C, D)
        txt = b.sent[-1][0]
        ok("فحص مباشر" in txt and "@u25" in txt and "@u10" not in txt and "(30" not in txt, txt)
        ok(any("أتأكد من" in m[0] for m in b.sent), "رسالة انتظار الفحص")
        ok("10" in txt.split("\n")[0] or "— 10:" in txt, txt.split("\n")[0])

    def test_unfollowers_and_links(self):
        fing = users(30, "u")
        fers = [fing[i] for i in range(0, 30, 3)]            # 10 يتابعونه
        b = FakeBot(fers, fing)
        b.ig_unfollowers(C, D)
        txt = b.sent[-1][0]
        ok("يتابعها وهي ما تتابعه" in txt and "— 20:" in txt and "@u1" in txt and "@u0" not in txt, txt[:100])
        ok("instagram.com" not in txt, "20 اسم: بدون روابط")
        b2 = FakeBot([], users(5, "z"))
        b2.ig_unfollowers(C, D)
        ok("instagram.com/z0" in b2.sent[-1][0] and "instagram.com/z4" in b2.sent[-1][0], "قائمة قصيرة: روابط")
        b3 = FakeBot(users(3, "q"), users(3, "q"))
        b3.ig_unfollowers(C, D)
        ok("✅ كل اللي يتابعهم" in b3.sent[-1][0] and "يتابعونه" in b3.sent[-1][0])

    def test_count_syntax_parsed(self):
        ok(dm_core.parse_text_command("1 200") == {"type": "choice", "n": 1, "count": 200})
        ok(dm_core.parse_text_command("٤ ٣٠٠") == {"type": "choice", "n": 4, "count": 300})
        ok(dm_core.parse_text_command("2") == {"type": "choice", "n": 2})

    def test_render_list_bidi_safe(self):
        out = dm_core.render_list("👥 المتابعين", [{"username": "ab_c", "name": "محمد Ali 😀", "private": True}], who="x.y",
                                  links=True)
        lines = out.split("\n")
        ok(dict.__getitem__(dm_core.M, "after_ig_menu")[0].count("\u200e1 200\u200e") == 1, "مثال العدد معزول LTR")
        ok(lines[1].startswith(dm_core.LRM + "1. @ab_c") and dm_core.FSI in lines[1] and dm_core.PDI in lines[1], lines)
        ok(lines[0].count(dm_core.LRM) == 2 and "@x.y" in lines[0], "اليوزر معزول LTR بالعنوان")
        ok(lines[2].endswith("instagram.com/ab_c"), lines)

    def test_greeting_varies_and_has_nick(self):
        b = FakeBot([], [])
        b.nick_for = lambda pk: "Ali ✨ علي"
        seen = {b.help_text(C).split("\n")[0] for _ in range(60)}
        ok(len(seen) >= 4 and all("me" in g and "Ali" in g for g in seen), seen)
        b.nick_for = lambda pk: ""
        ok(all(g.split("\n")[0].count("—") == 0 for g in [b.help_text(C)] * 5), "بدون نك نيم: يوزر بس")


class MediaTests(DestinationTests):
    def photo(self, iid, **kw):
        d = {"item_id": iid, "user_id": "201", "item_type": "media", "timestamp": int(self.T[0] * 1e6),
             "media": {"media_type": 1, "image_versions2": {"candidates": [{"url": "http://cdn/s.jpg", "width": 320},
                                                                             {"url": "http://cdn/b.jpg", "width": 1080}]}}}
        d.update(kw)
        return d

    def test_photo_shapes_detected(self):
        self.make()
        t = self.svc._media_target
        ok(t(self.photo("a")) == ("photo", "http://cdn/b.jpg", ""), "أكبر دقة")
        nested = {"item_type": "media", "media": {"carousel_media": [{"image_versions2": {"candidates": [{"url": "http://c/1.jpg"}]}}]}}
        ok(t(nested)[:2] == ("photo", "http://c/1.jpg"), "كاروسيل")
        flat = {"item_type": "media", "media": {"media_type": 1}, "url": "http://c/f.jpg"}
        ok(t(flat)[:2] == ("photo", "http://c/f.jpg"), "شكل بديل")
        both = {"item_type": "media", "media": {"video_versions": [{"url": "http://c/v.mp4"}],
                                                "image_versions2": {"candidates": [{"url": "http://c/t.jpg"}]}}}
        ok(t(both)[0] == "video", "الفيديو أولاً")

    def test_video_then_photo_deleted_no_double_forward(self):
        self.make()
        video = {"item_id": "v1", "user_id": "201", "item_type": "media", "timestamp": int((self.T[0] - 4) * 1e6),
                 "media": {"media_type": 2, "video_versions": [{"url": "http://cdn/v.mp4"}]}}
        photo = self.photo("p1", timestamp=int((self.T[0] - 3) * 1e6))
        newest = self.item("n1", "202", "الأحدث", off=-1)
        keep = self.item("k0", "202", "رسالة أقدم باقية", off=-20)
        copied = []
        self.host.copy_media = lambda dest, url, kind, mb: copied.append((kind, url)) or True
        self.feed([newest, photo, video, keep])
        ok(copied == [("video", "http://cdn/v.mp4"), ("photo", "http://cdn/b.jpg")] or
           sorted(copied) == sorted([("video", "http://cdn/v.mp4"), ("photo", "http://cdn/b.jpg")]), copied)
        for _ in range(3):
            self.feed([newest, keep])                        # انحذفوا الاثنين
        ok(len(copied) == 2, f"ما ينسخ ثانية عند الحذف: {copied}")
        gone = [t for t in self.cl.texts("MSG9") if "محذوفة" in t]
        ok(len(gone) == 2, gone)

    def test_unreadable_media_not_silent(self):
        self.make()
        odd = {"item_id": "x1", "user_id": "201", "item_type": "media", "timestamp": int(self.T[0] * 1e6), "media": {"weird": 1}}
        self.feed([odd])
        ok(any("ما قدرت أنسخه" in t for t in self.cl.texts("MED9")), self.cl.texts("MED9"))

    def test_log_skips_noise_and_duplicates(self):
        self.make()
        self.feed()
        def act(iid, uid, d):
            return {"item_id": iid, "user_id": uid, "item_type": "action_log", "timestamp": int(self.T[0] * 1e6),
                    "action_log": {"description": d}}
        self.feed([act("a1", "201", "ana named the group حي"), act("a2", "201", "ana reacted 😂 to a message"),
                   act("a3", "201", "ana changed the theme to Custom."), act("a4", "201", "ana named the group حي")])
        self.feed([act("a1", "201", "ana named the group حي")])
        got = self.cl.texts("LOG9")
        ok(len(got) == 1 and "named the group" in got[0], got)
        self.make()
        self.feed()
        self.feed([act("b1", "201", "ana removed bob from the group")])
        ok(any("removed bob" in t for t in self.cl.texts("LOG9")), "الطرد يبقى")


class GroupFollowTests(tf.Base):
    def test_notback_command_and_links(self):
        self.followers = [{"pk": "201", "username": "user1"}]
        self.host.follow_list = lambda kind: self.followers if kind == "followers" else [
            {"pk": "201", "username": "user1", "full_name": "A"}, {"pk": "205", "username": "user5", "full_name": "E"},
            {"pk": "206", "username": "user6", "full_name": "F"}]
        self.say(".غير مبادلين")
        self.svc._slow().wait_idle() if hasattr(self.svc._slow(), "wait_idle") else None
        tx = "\n".join(self.cl.texts("G1"))
        ok(len(self.images) == 1, "صورة")
        ok("وهي ما تتابعه: 2" in tx.replace(dm_core.LRM, "") and "@boss" in tx and "instagram.com/user5" in tx and "instagram.com/user1" not in tx, tx)
        ok(dm_core.LRM in tx, "روابط LTR")


if __name__ == "__main__":
    suite = unittest.TestSuite()
    for cls in (ListTests, MediaTests, GroupFollowTests):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(cls))
    # DestinationTests الأصلية ما نعيد تشغيلها هنا (لها ملفها)
    suite._tests = [t for t in suite._tests if not (isinstance(t, DestinationTests) and type(t) is DestinationTests)]
    res = unittest.TextTestRunner(verbosity=0).run(suite)
    print(f"{CHECKS[0]} checks passed" if res.wasSuccessful() else "FAILED")
    sys.exit(0 if res.wasSuccessful() else 1)
