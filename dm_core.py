#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوت دايركت انستا (Termux) — يدخل بالسيشن ايدي

  🎬 رابط/شير ريلز أو فيديو تيك توك  ← قائمة جودات ← يرسل الفيديو
  📸 ستوري <يوزر> أو رابط ستوري        ← ستوريات انستا
  🎵 تيك <يوزر>  /  📷 انستا <يوزر>    ← معلومات الحساب + حالته (انستا: + يتابعهم وما يتابعونه)
  🔒 كل شي مشروط بمتابعة حساب المالك (follow_username) + حساب البوت نفسه (بالمعرّف، يشتغل حتى لو تغيّرت اليوزرات)

(نواة التحميل — تُستخدم من igbot.py مع نظام النقاط ومجموعات ايجة)
"""

import argparse
import json
import logging
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests

BASE = Path(__file__).resolve().parent
# مكان البيانات: DATA_DIR أو Volume ريلوي (يبقى بعد إعادة النشر) أو نفس مجلد البرنامج
DATA = Path(os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or BASE)
CONFIG_PATH = DATA / "config.json"
STATE_PATH = DATA / "state.json"
SETTINGS_PATH = DATA / "ig_settings.json"
COOKIES_PATH = DATA / "ig_cookies.txt"
from igcommon import (Dedup, VarDict, ai_plan, time_block, load_character, account_line, tone_guard_text,  # noqa: E402
                      follow_gap, gap_notes, utag, ltr, iso)
import vision  # noqa: E402

TMP_DIR = DATA / "tmp"
LOG_PATH = DATA / "bot.log"
DB_PATH = DATA / "igbot.db"

log = logging.getLogger("igbot")

UA_WEB = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
HTTP = requests.Session()
HTTP.headers.update({"User-Agent": UA_WEB, "Accept-Language": "en-US,en;q=0.9"})

# ───────────────────────── الإعدادات ─────────────────────────
DEFAULTS = {
    "sessionid": "",              # سيشن ايدي حساب البوت
    "follow_username": "V6IL9V",  # الحساب اللي لازم يتابعونه
    "brand": "@V6IL9V",           # يظهر بآخر معلومات الحساب
    "poll_seconds": 3,            # فحص الرسائل وقت الهدوء (ثواني)
    "poll_fast_seconds": 0.7,     # فحص الرسائل وقت النشاط (أسرع شي معقول لانستا)
    "fast_window_seconds": 120,   # كم ثانية يبقى بوضع السرعة بعد آخر رسالة
    "pending_every": 3,           # فحص طلبات الرسائل كل كم دورة (بالخلفية، ما يوقف الفحص الرئيسي)
    "ig_delay": [0.1, 0.4],       # تأخير عشوائي (ثواني) قبل كل طلب انستا بعميل الفحص والردود. كان [1,3] = ~2ث ضايعة بكل طلب. 0 = بدون
    "media_delay": [0.5, 1.5],    # نفس الشي لعميل رفع الملفات (خارج مسار الردود)
    "slow_cycle_seconds": 4.0,    # دورة فحص أبطأ من هذا تنكتب بالسجل مع تفصيل وين راح الوقت
    "anti_dup": True,             # تنويع النصوص المكررة حتى ما تنعتبر سبام
    "ai_tier": "fast",            # fast = أسرع موديل لردود الذكاء (strong = أقوى وأبطأ)
    "max_video_mb": 80,           # أكبر حجم فيديو يرسله
    "list_default": 150,          # قوائم انستا: العدد الافتراضي (المستخدم يحدد: «1 300»)
    "list_max": 600,              # أقصى عدد يقدر المستخدم يطلبه
    "list_links_max": 10,         # روابط بروفايل مع كل اسم لو القائمة بهالحجم أو أقل
    "list_scan_max": 3000,        # أقصى قراءة لقائمتي المتابعين/المتابَعين لمقارنة «ما يتابعونه»
    "follow_scan_seconds": 90,    # أقصى وقت لقراءة قائمة متابعين وحدة (بعده تنعتبر ناقصة وتنفحص الأسماء لحالها)
    "verify_max": 120,            # أقصى عدد حسابات ينفحصون واحد واحد لما قائمة المتابعين تطلع ناقصة
    "verify_seconds": 45,         # أقصى وقت لهالفحص (اللي ما لحق ينفحص ما ينعرض)
    "story_max": 10,              # أكبر عدد ستوريات بالمرة
    "pending_ttl_min": 15,        # صلاحية قائمة الاختيارات
    "username": "",               # اختياري: دخول بيوزر وباسورد إذا السيشن ما اشتغل
    "password": "",
    "mode": "both",               # dm = تحميل فقط | groups = كروبات فقط | both = الاثنين
    "workers": 8,                 # المسار السريع: نقاط/ردود/أوامر (مستخدمين بنفس الوقت)
    "heavy_workers": 6,           # المسار الثقيل: تحميل/ستوريات/بروفايلات/ذكاء اصطناعي (منفصل عن النقاط)
    "media_client": True,         # عميل ثاني لرفع الملفات حتى ما يوقف الفحص والردود
    "cards": True,                # بطاقات صور (بروفايل/قوائم) بالإضافة للنص
    "follow_scan_max": 20000,     # أقصى عدد متابعين/متابَعين يقرأهم البوت
    "points": {},                 # إعدادات النقاط (انظر economy.ECO_DEFAULTS)
    "groups": {},                 # إعدادات الكروبات (انظر group_service.GROUP_DEFAULTS)
}


def clean_sid(s):
    s = (s or "").strip().strip("\"'")
    m = re.search(r"sessionid=([^;\s]+)", s)
    if m:
        s = m.group(1)
    return s


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except Exception:
        pass


def load_config(interactive=True):
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text("utf-8")))
        except Exception as e:
            print("⚠️ config.json فيه خطأ:", e)
    if os.environ.get("IG_SESSIONID"):
        cfg["sessionid"] = os.environ["IG_SESSIONID"]
    raw = os.environ.get("CONFIG_JSON", "").strip()           # أي إعداد من متغير بيئة (Railway) بدون config.json
    if raw:
        try:
            cfg.update(json.loads(raw))
        except Exception as e:
            print("⚠️ CONFIG_JSON فيه خطأ:", e)
    for env_key, cfg_key in (("FOLLOW_USERNAME", "follow_username"), ("BRAND", "brand"), ("BOT_MODE", "mode")):
        v = os.environ.get(env_key, "").strip()
        if v:
            cfg[cfg_key] = v
    cfg["sessionid"] = clean_sid(cfg.get("sessionid"))
    if interactive and not cfg["sessionid"] and not (cfg.get("username") and cfg.get("password")):
        print("الصق السيشن ايدي (sessionid) حق حساب البوت ثم Enter:")
        cfg["sessionid"] = clean_sid(input("> "))
        save_config(cfg)
    return cfg


# ───────────────────────── أدوات نصوص ─────────────────────────
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
INVISIBLE = re.compile("[​-‏‪-‮⁦-⁩﻿]")


def clean_text(s):
    return INVISIBLE.sub("", s or "").translate(AR_DIGITS).strip()


def to_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def num(v):
    return f"{to_int(v):,}"


def yn(v):
    return "نعم ✅" if v else "لا ❌"


def fmt_ts(ts, zero="غير معروف"):
    ts = to_int(ts)
    if ts <= 0:
        return zero
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S") + " UTC"
    except Exception:
        return zero


def fmt_size(b):
    if not b:
        return ""
    b = float(b)
    if b >= 1024 * 1024:
        return f"{b / 1024 / 1024:.1f}MB"
    return f"{b / 1024:.0f}KB"


def fmt_dur(sec):
    s = to_int(sec)
    return f"{s // 60}:{s % 60:02d}"


def ago(ts):
    d = int(time.time()) - to_int(ts)
    if d < 90:
        return "قبل لحظات"
    if d < 3600:
        return f"قبل {d // 60} دقيقة"
    if d < 86400:
        return f"قبل {d // 3600} ساعة"
    return f"قبل {d // 86400} يوم"


_EN = ["0️⃣", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]


def emoji_num(i):
    return _EN[i] if 0 <= i <= 9 else f"{i}-"


def chunk_text(text, limit=450):
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = (cur + "\n" + line) if cur else line
    if cur:
        out.append(cur)
    return [c for c in out if c.strip()]


COUNTRIES_RAW = """AD:أندورا|AE:الإمارات|AF:أفغانستان|AG:أنتيغوا وباربودا|AI:أنغويلا|AL:ألبانيا|AM:أرمينيا|AO:أنغولا|
AQ:أنتاركتيكا|AR:الأرجنتين|AS:ساموا الأمريكية|AT:النمسا|AU:أستراليا|AW:أروبا|AX:جزر أولاند|AZ:أذربيجان|
BA:البوسنة والهرسك|BB:بربادوس|BD:بنغلاديش|BE:بلجيكا|BF:بوركينا فاسو|BG:بلغاريا|BH:البحرين|BI:بوروندي|BJ:بنين|
BL:سان بارتيلمي|BM:برمودا|BN:بروناي|BO:بوليفيا|BQ:هولندا الكاريبية|BR:البرازيل|BS:الباهاما|BT:بوتان|
BV:جزيرة بوفيه|BW:بوتسوانا|BY:بيلاروسيا|BZ:بليز|CA:كندا|CC:جزر كوكوس|CD:الكونغو الديمقراطية|CF:أفريقيا الوسطى|
CG:الكونغو|CH:سويسرا|CI:ساحل العاج|CK:جزر كوك|CL:تشيلي|CM:الكاميرون|CN:الصين|CO:كولومبيا|CR:كوستاريكا|CU:كوبا|
CV:الرأس الأخضر|CW:كوراساو|CX:جزيرة كريسماس|CY:قبرص|CZ:التشيك|DE:ألمانيا|DJ:جيبوتي|DK:الدنمارك|DM:دومينيكا|
DO:الدومينيكان|DZ:الجزائر|EC:الإكوادور|EE:إستونيا|EG:مصر|EH:الصحراء الغربية|ER:إريتريا|ES:إسبانيا|ET:إثيوبيا|
FI:فنلندا|FJ:فيجي|FK:جزر فوكلاند|FM:ميكرونيزيا|FO:جزر فارو|FR:فرنسا|GA:الغابون|GB:بريطانيا|GD:غرينادا|GE:جورجيا|
GF:غويانا الفرنسية|GG:غيرنزي|GH:غانا|GI:جبل طارق|GL:غرينلاند|GM:غامبيا|GN:غينيا|GP:غوادلوب|GQ:غينيا الاستوائية|
GR:اليونان|GS:جورجيا الجنوبية|GT:غواتيمالا|GU:غوام|GW:غينيا بيساو|GY:غيانا|HK:هونغ كونغ|HM:جزيرة هيرد|HN:هندوراس|
HR:كرواتيا|HT:هايتي|HU:المجر|ID:إندونيسيا|IE:أيرلندا|IL:إسرائيل|IM:جزيرة مان|IN:الهند|IO:إقليم المحيط الهندي|
IQ:العراق|IR:إيران|IS:آيسلندا|IT:إيطاليا|JE:جيرسي|JM:جامايكا|JO:الأردن|JP:اليابان|KE:كينيا|KG:قرغيزستان|
KH:كمبوديا|KI:كيريباتي|KM:جزر القمر|KN:سانت كيتس ونيفيس|KP:كوريا الشمالية|KR:كوريا الجنوبية|KW:الكويت|
KY:جزر كايمان|KZ:كازاخستان|LA:لاوس|LB:لبنان|LC:سانت لوسيا|LI:ليختنشتاين|LK:سريلانكا|LR:ليبيريا|LS:ليسوتو|
LT:ليتوانيا|LU:لوكسمبورغ|LV:لاتفيا|LY:ليبيا|MA:المغرب|MC:موناكو|MD:مولدوفا|ME:الجبل الأسود|MF:سان مارتن|
MG:مدغشقر|MH:جزر مارشال|MK:مقدونيا الشمالية|ML:مالي|MM:ميانمار|MN:منغوليا|MO:ماكاو|MP:جزر ماريانا الشمالية|
MQ:مارتينيك|MR:موريتانيا|MS:مونتسرات|MT:مالطا|MU:موريشيوس|MV:المالديف|MW:مالاوي|MX:المكسيك|MY:ماليزيا|
MZ:موزمبيق|NA:ناميبيا|NC:كاليدونيا الجديدة|NE:النيجر|NF:جزيرة نورفولك|NG:نيجيريا|NI:نيكاراغوا|NL:هولندا|
NO:النرويج|NP:نيبال|NR:ناورو|NU:نيوي|NZ:نيوزيلندا|OM:عُمان|PA:بنما|PE:بيرو|PF:بولينيزيا الفرنسية|
PG:بابوا غينيا الجديدة|PH:الفلبين|PK:باكستان|PL:بولندا|PM:سان بيير وميكلون|PN:جزر بيتكيرن|PR:بورتوريكو|
PS:فلسطين|PT:البرتغال|PW:بالاو|PY:باراغواي|QA:قطر|RE:ريونيون|RO:رومانيا|RS:صربيا|RU:روسيا|RW:رواندا|
SA:السعودية|SB:جزر سليمان|SC:سيشل|SD:السودان|SE:السويد|SG:سنغافورة|SH:سانت هيلانة|SI:سلوفينيا|SJ:سفالبارد|
SK:سلوفاكيا|SL:سيراليون|SM:سان مارينو|SN:السنغال|SO:الصومال|SR:سورينام|SS:جنوب السودان|ST:ساو تومي وبرينسيبي|
SV:السلفادور|SX:سينت مارتن|SY:سوريا|SZ:إسواتيني|TC:جزر تركس وكايكوس|TD:تشاد|TF:الأقاليم الفرنسية الجنوبية|
TG:توغو|TH:تايلاند|TJ:طاجيكستان|TK:توكيلاو|TL:تيمور الشرقية|TM:تركمانستان|TN:تونس|TO:تونغا|TR:تركيا|
TT:ترينيداد وتوباغو|TV:توفالو|TW:تايوان|TZ:تنزانيا|UA:أوكرانيا|UG:أوغندا|UM:جزر الولايات المتحدة النائية|
US:الولايات المتحدة|UY:أوروغواي|UZ:أوزبكستان|VA:الفاتيكان|VC:سانت فنسنت|VE:فنزويلا|VG:جزر فيرجن البريطانية|
VI:جزر فيرجن الأمريكية|VN:فيتنام|VU:فانواتو|WF:واليس وفوتونا|WS:ساموا|XK:كوسوفو|YE:اليمن|YT:مايوت|
ZA:جنوب أفريقيا|ZM:زامبيا|ZW:زيمبابوي"""
COUNTRIES = dict(p.strip().split(":", 1) for p in COUNTRIES_RAW.replace("\n", "").split("|") if ":" in p)

LANGS_RAW = ("ar:العربية|en:الإنجليزية|es:الإسبانية|fr:الفرنسية|de:الألمانية|it:الإيطالية|pt:البرتغالية|"
             "ru:الروسية|tr:التركية|id:الإندونيسية|ms:الماليزية|th:التايلاندية|vi:الفيتنامية|ja:اليابانية|"
             "ko:الكورية|zh:الصينية|hi:الهندية|ur:الأردية|fa:الفارسية|he:العبرية|nl:الهولندية|pl:البولندية|"
             "ro:الرومانية|sv:السويدية|uk:الأوكرانية|el:اليونانية|cs:التشيكية|hu:المجرية|bn:البنغالية|"
             "tl:الفلبينية|fil:الفلبينية|ku:الكردية|sw:السواحلية|bg:البلغارية|sr:الصربية|hr:الكرواتية|"
             "da:الدنماركية|fi:الفنلندية|no:النرويجية|nb:النرويجية")
LANGS = dict(p.split(":", 1) for p in LANGS_RAW.split("|"))


def flag(code):
    code = (code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(ch) - 65) for ch in code)


def country_text(code):
    code = (code or "").upper()
    if not code:
        return "غير معروف"
    return f"{COUNTRIES.get(code, code)} {flag(code)}".strip()


def lang_text(code):
    code = (code or "").lower()
    if not code:
        return "غير معروف"
    return LANGS.get(code.split("-")[0].split("_")[0], code)


def setting_text(v):
    if v is None:
        return "غير معروف"
    return {0: "للجميع 🌍", 1: "الأصدقاء 👥", 2: "لا أحد 🚫", 3: "لا أحد 🚫"}.get(v, str(v))


def visibility_text(v):
    if v is None:
        return "غير معروف"
    return {0: "للجميع 🌍", 1: "للجميع 🌍", 2: "مقيد 🚫"}.get(v, str(v))


# ───────────────────────── الرسائل ─────────────────────────
HELLOS = ["👋 أهلاً {who}", "هلا والله {who} 👋", "يا هلا {who} 🌟", "مرحباً {who} 🙌", "أهلاً بيك {who}",
          "هلا {who} 😊", "حياك الله {who}", "منوّر {who} ✨"]
M = VarDict({
    "help_body": ["🎬 ارسل رابط ريلز أو شير ريلز أو فيديو تيك توك ← أحمله لك وتختار الجودة\n"
             "📸 ستوري + يوزر ← مثال: ستوري v6il9v\n"
             "🎵 تيك + يوزر ← معلومات حساب تيك توك (مثال: تيك v6ll9v)\n"
             "📷 انستا + يوزر ← معلومات حساب انستا (مثال: انستا v6il9v)\n"
             "✍️ أو ارسل اليوزر لحاله وأسألك شنو تريد\n"
             "🤖 اسأل + سؤالك ← جواب ذكي\n"
             "🎖 نقاطي | توب | رتب | مهام   (مستويات 1-100 من التفاعل بالكروب)"],
    "follow": ("⚠️ لازم تتابع الحسابات التالية أول عشان تستخدم البوت:\n"
               "{links}\n"
               "بعد ما تتابع ارسل كلمة: تم"),
    "gate_error": ["⚠️ ما قدرت أتأكد من المتابعة هسه، جرب بعد دقيقة.", "⚠️ فحص المتابعة ما اشتغل هسه، جرب بعد دقيقة.", "⚠️ تعذّر التأكد من المتابعة مؤقتاً، حاول بعد دقيقة."],
    "rate": ["⏳ هدّي شوي، طلبات كثيرة. جرب بعد دقيقتين.", "⏳ كثّرت علي الطلبات، استنى دقيقتين وجرب.", "⏳ شوي شوي، ارجع بعد دقيقتين."],
    "working": ["⏳ لحظة...", "⏳ ثواني وأرجعلك...", "⌛ دقيقة وأخلّصها...", "🔄 دا أشتغل عليها...", "⏳ شوي وتجيك..."],
    "downloading": ["⬇️ جاري التحميل والإرسال...", "⬇️ دا أنزّله وأرسله لك...", "📥 يتحمّل هسه، ثواني...", "⬇️ التحميل شغّال، لحظة..."],
    "one_quality": "🎬 {title}\n(متوفرة جودة وحدة فقط)",
    "no_pending": ["ما عندي طلب مفتوح. ارسل رابط أو يوزر أول 🙂", "ما في طلب مفتوح عندي، ارسل رابط أو يوزر أول.", "ماكو طلب مفتوح، ابعث رابط أو يوزر وأبدأ."],
    "bad_choice": ["رقم غير صحيح، ارسل واحد من الأرقام اللي بالقائمة.", "هذا الرقم مو بالقائمة، اختار واحد من اللي فوق.", "اختيار غلط، ارسل رقم من القائمة."],
    "too_big": "⚠️ الفيديو كبير جداً، اختار جودة أقل أو جرب فيديو ثاني.",
    "upload_fail": "⚠️ حملت الملف بس ما قدرت أرسله بالدايركت.",
    "upload_fail_link": "⚠️ ما قدرت أرسل الملف مباشرة، هذا رابط التحميل (ينتهي بعد فترة):\n{url}",
    "done_n": "✅ تم إرسال {n} من {total}",
    "err_notfound": "❌ ما لقيت المحتوى — الرابط غلط أو انحذف أو الحساب مو ظاهر.",
    "err_private": "🔒 المحتوى من حساب خاص أو ما أقدر أوصله.",
    "err_busy": ["⏳ انستا/تيك توك محدد الطلبات مؤقتاً، جرب بعد شوي.", "⏳ المنصة حاظرة الطلبات شوي، جرب بعد دقايق.", "⏳ في حد طلبات مؤقت من المنصة، ارجع بعد شوي."],
    "err_login": "⚠️ جلسة البوت انتهت، صاحب البوت لازم يحدّث السيشن.",
    "err_nolib": "⚠️ خاصية التحميل غير مفعّلة (yt-dlp مو مثبت).",
    "err_generic": ["❌ صار خطأ وما قدرت أكمل. تأكد من الرابط وجرب مرة ثانية.", "❌ ما كملت العملية، تأكد من الرابط وحاول مرة ثانية.", "❌ صار شي غلط، شيّك على الرابط وجرب ثانية."],
    "tt_blocked": "⚠️ تيك توك حاظر الطلب مؤقتاً (كابتشا/حد طلبات). جرب بعد شوي.",
    "unsupported_highlights": "ℹ️ الهايلايت غير مدعوم حالياً، ارسل يوزر الحساب لتحميل ستوريات اليوم.",
    "no_stories": "ما عند \u200e@{user}\u200e ستوريات حالياً.",
    "no_stories_private": "\u200f🔒 \u200e@{user}\u200e حساب خاص وما أقدر أشوف ستورياته.",
    "platform_menu": ["\u200f🔎 \u200e@{user}\u200e — شنو تريد؟\n1️⃣ معلومات تيك توك\n2️⃣ معلومات انستا\n3️⃣ ستوريات انستا",
                      "\u200f🔎 \u200e@{user}\u200e — شنو اسوي بيه؟\n1️⃣ معلومات تيك توك\n2️⃣ معلومات انستا\n3️⃣ ستوريات انستا",
                      "🔎 تريد شنو من \u200e@{user}\u200e؟\n1️⃣ معلومات تيك توك\n2️⃣ معلومات انستا\n3️⃣ ستوريات انستا"],
    "after_ig_menu": ["تريد شي زيادة؟\n1️⃣ يتابعهم وما يتابعونه (اللي يتابعهم الحساب وهم ما يتابعونه)\n2️⃣ ستوريات الحساب\n(للعدد: رقم ثم عدد، مثال: \u200e1 200\u200e)",
                      "شي ثاني؟\n1️⃣ يتابعهم وما يتابعونه\n2️⃣ ستوريات الحساب\n(مثال: \u200e1 300\u200e = أول 300 حساب)",
                      "تريد أكثر؟\n1️⃣ يتابعهم وما يتابعونه (أسماء ما تبادله المتابعة)\n2️⃣ ستوريات الحساب\n(تكدر تحدد العدد: \u200e1 150\u200e)"],
    "gap_verifying": "⏳ انستا ما رجّع القائمة كاملة، أتأكد من {n} حساب واحد واحد حتى ما يطلع عندك أحد يتابعه فعلاً. أمهلني شوي.",
    "gap_all_back": "✅ كل اللي يتابعهم \u200e@{who}\u200e يتابعونه (قارنت القائمتين).",
    "list_empty": "ℹ️ ما لقيت قائمة أقرأها: فاضية أو مخفية من صاحب الحساب.",
    "list_private": "🔒 الحساب خاص وما أقدر أشوف قوائمه.",
    "no_funds": ("💸 رصيدك ما يكفي — المطلوب {cost} نقطة ورصيدك {bal}.\n"
                 "اكتب «يومي» تاخذ راتبك، أو «مهام» تشوف كيف تجمع نقاط."),
    "welcome_pts": "🎁 هلا فيك! هديتك الترحيبية {n} نقطة.\nاكتب «نقاطي» تشوف مستواك، و«رتب» تشوف سلّم الرتب.",
    "receipt": "💰 خُصم {cost} نقطة — رصيدك {bal}",
    "ai_off": "🤖 خاصية الذكاء الاصطناعي مو مفعّلة حالياً.",
    "ai_fail": ["🤖 ما قدرت أجاوب هسه، جرب بعد شوي.", "🤖 تعبت شوي وما طلع لي جواب، جرب مرة ثانية.", "🤖 الجواب ما وصل هسه، جرب بعد لحظات."],
})


# ───────────────────────── أخطاء ─────────────────────────
class TooBig(Exception):
    pass


class Blocked(Exception):
    pass


class MissingLib(Exception):
    pass


class PrivateContent(Exception):
    """محتوى حساب خاص — البوت ما يعرضه حتى لو حسابه يتابع صاحبه."""


def _err_text(e):
    return f"{type(e).__name__}: {e}".lower()


def is_not_found(e):
    if type(e).__name__ in ("UserNotFound", "ClientNotFoundError", "MediaNotFound", "NotFound"):
        return True
    if getattr(getattr(e, "response", None), "status_code", None) == 404:
        return True
    s = _err_text(e)
    return "404" in s or "not found" in s or "no longer available" in s


def is_login_required(e):
    s = _err_text(e)
    return (type(e).__name__ in ("LoginRequired", "ClientLoginRequired")
            or "login_required" in s or "login required" in s)


def is_throttled(e):
    name = type(e).__name__
    s = _err_text(e)
    return ("Throttled" in name or "PleaseWait" in name or "RateLimit" in name
            or "429" in s or "wait a few minutes" in s or "too many requests" in s)


def is_private_err(e):
    s = _err_text(e)
    return "private" in s or "not authorized" in s or "forbidden" in s or "403" in s


def explain_error(e):
    if isinstance(e, TooBig):
        return M["too_big"]
    if isinstance(e, PrivateContent):
        return M["err_private"]
    if isinstance(e, MissingLib):
        return M["err_nolib"]
    if isinstance(e, Blocked):
        return M["tt_blocked"]
    if is_throttled(e):
        return M["err_busy"]
    if is_login_required(e):
        return M["err_login"]
    if is_private_err(e):
        return M["err_private"]
    if is_not_found(e):
        return M["err_notfound"]
    return M["err_generic"]


# ───────────────────────── تحليل الرسائل (روابط/أوامر) ─────────────────────────
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
IG_RESERVED = {"reel", "reels", "p", "tv", "stories", "explore", "accounts", "direct", "about", "tags",
               "locations", "web", "challenge", "developer", "legal", "privacy", "press", "api", "emails",
               "share", "s", "oauth", "session", "nametag", "topics", "directory", "ar", "en"}
IG_HOSTS = {"instagram.com", "m.instagram.com", "l.instagram.com", "instagr.am"}
PRIORITY = ["ig_story", "ig_media", "tt_video", "ig_share", "tt_profile", "ig_profile", "unsupported"]

KW_STORY = {"ستوري", "ستوريات", "ستوريز", "story", "stories"}
KW_TT = {"تيك", "تيكتوك", "تك", "tt", "tiktok"}
KW_IG = {"انستا", "انستغرام", "إنستا", "انستجرام", "ig", "insta", "instagram"}
KW_INFO = {"معلومات", "info", "بحث", "ابحث"}
KW_HELP = {"/start", "start", "help", "مساعدة", "مساعده", "قائمة", "القائمة", "menu", "مرحبا", "هلا", "اهلا",
           "أهلا", "السلام", "سلام", "hi", "hello", "ابدأ", "ابدا"}
KW_DONE = {"تم", "تمت", "تابعت", "done", "ok", "اوك", "خلصت", "✅"}
KW_IGNORE = {"شكرا", "شكراً", "مشكور", "تسلم", "thanks", "thx", "👍", "❤️", "🙏"}


def unwrap_url(u):
    try:
        p = urlparse(u)
        if p.netloc.lower() == "l.instagram.com":
            q = parse_qs(p.query).get("u")
            if q:
                return unquote(q[0])
    except Exception:
        pass
    return u


def classify_url(u):
    u = unwrap_url(u).rstrip(").,!?،؛»\"'")
    try:
        p = urlparse(u)
    except Exception:
        return None
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path or "/"
    if host in IG_HOSTS:
        m = re.match(r"^/stories/([A-Za-z0-9_.]+)(?:/(\d+))?", path)
        if m:
            if m.group(1).lower() == "highlights":
                return ("unsupported", {"what": "highlights"})
            return ("ig_story", {"username": m.group(1), "story_id": m.group(2)})
        if re.match(r"^/(?:share|s)/", path):
            return ("ig_share", {"url": u})
        m = re.match(r"^/(?:[A-Za-z0-9_.]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]{9,})", path)
        if m and m.group(1).lower() != "audio":
            return ("ig_media", {"code": m.group(1), "url": u})
        m = re.match(r"^/([A-Za-z0-9_.]{1,30})/?$", path)
        if m and m.group(1).lower() not in IG_RESERVED:
            return ("ig_profile", {"username": m.group(1)})
        return None
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        sub = host.split(".")[0]
        if re.search(r"/(?:video|photo)/\d+", path) or sub in ("vm", "vt") or re.match(r"^/(?:t|v)/", path):
            return ("tt_video", {"url": u})
        m = re.match(r"^/@([A-Za-z0-9_.]{1,24})/?$", path)
        if m:
            return ("tt_profile", {"username": m.group(1)})
    return None


def iter_strings(obj, depth=0):
    if depth > 8:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from iter_strings(v, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from iter_strings(v, depth + 1)


def find_codes(obj, depth=0):
    """يدور على كود ميديا انستا داخل أي كائن (ريلز/بوست مشارك)."""
    if depth > 8:
        return
    if isinstance(obj, dict):
        code = obj.get("code")
        if (isinstance(code, str) and 9 <= len(code) <= 40 and re.fullmatch(r"[A-Za-z0-9_-]+", code)
                and ("media_type" in obj or "product_type" in obj
                     or "video_versions" in obj or "image_versions2" in obj)):
            yield code
        for v in obj.values():
            yield from find_codes(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_codes(v, depth + 1)


SKIP_TYPES = {"like", "action_log", "placeholder", "raven_media", "voice_media", "animated_media", "reaction"}
NO_DEEP = SKIP_TYPES | {"reel_share"}


def extract_candidates(item):
    cands, texts = [], []
    t = item.get("item_type") or ""
    if isinstance(item.get("text"), str):
        texts.append(item["text"])
    link = item.get("link")
    if isinstance(link, dict):
        if isinstance(link.get("text"), str):
            texts.append(link["text"])
        ctx = link.get("link_context")
        if isinstance(ctx, dict) and isinstance(ctx.get("link_url"), str):
            texts.append(ctx["link_url"])
    for tx in texts:
        cands += URL_RE.findall(tx)
    if t not in NO_DEEP:
        for s in iter_strings(item):
            if "instagram.com" in s or "tiktok.com" in s or "instagr.am" in s:
                cands += URL_RE.findall(s)
        for code in find_codes(item):
            cands.append(f"https://www.instagram.com/p/{code}/")
        ss = item.get("story_share")
        if isinstance(ss, dict) and isinstance(ss.get("media"), dict):
            media = ss["media"]
            un = (media.get("user") or {}).get("username")
            pk = str(media.get("pk") or str(media.get("id", "")).split("_")[0])
            if un and pk.isdigit():
                cands.append(f"https://www.instagram.com/stories/{un}/{pk}/")
        prof = item.get("profile")
        if isinstance(prof, dict) and prof.get("username"):
            cands.append(f"https://www.instagram.com/{prof['username']}/")
    seen, out = set(), []
    for c in cands:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _uname_at(toks, i):
    if len(toks) > i:
        m = re.fullmatch(r"@?([a-z0-9_.]{1,30})", toks[i])
        if m:
            return m.group(1)
    return None


def parse_text_command(text):
    low = clean_text(text).lower()
    if not low:
        return {"type": "help"}
    if re.fullmatch(r"\d{1,2}", low):
        return {"type": "choice", "n": int(low)}
    m = re.fullmatch(r"(\d{1,2})\s+(\d{1,4})", low)          # «1 200» = خيار 1 بعدد 200
    if m:
        return {"type": "choice", "n": int(m.group(1)), "count": int(m.group(2))}
    if low in KW_DONE:
        return {"type": "done"}
    if low in KW_IGNORE:
        return None
    if low in KW_HELP:
        return {"type": "help"}
    toks = low.split()
    first = toks[0]
    if len(toks) >= 3 and toks[0] == "تيك" and toks[1] == "توك":
        u = _uname_at(toks, 2)
        return {"type": "tt_profile", "username": u} if u else {"type": "help"}
    if first in KW_STORY:
        u = _uname_at(toks, 1)
        return {"type": "story_user", "username": u} if u else {"type": "help"}
    if first in KW_TT:
        u = _uname_at(toks, 1)
        return {"type": "tt_profile", "username": u} if u else {"type": "help"}
    if first in KW_IG:
        u = _uname_at(toks, 1)
        return {"type": "ig_profile", "username": u} if u else {"type": "help"}
    if first in KW_INFO:
        u = _uname_at(toks, 1)
        return {"type": "bare_user", "username": u} if u else {"type": "help"}
    if len(toks) == 1:
        m = re.fullmatch(r"@?([a-z0-9_.]{2,30})", first)
        if m and re.search(r"[a-z]", first):
            return {"type": "bare_user", "username": m.group(1)}
    return {"type": "help"}


def parse_intent(item):
    t = item.get("item_type") or ""
    if t in SKIP_TYPES:
        return None
    found = []
    for u in extract_candidates(item):
        c = classify_url(u)
        if c:
            found.append(c)
    if found:
        found.sort(key=lambda c: PRIORITY.index(c[0]))
        kind, data = found[0]
        return {"type": kind, **data}
    text = item.get("text") if isinstance(item.get("text"), str) else ""
    if not text and t != "text":
        return None
    return parse_text_command(text)


def resolve_share(url):
    """روابط instagram.com/share/... تتحول لرابط الريلز الحقيقي."""
    try:
        r = HTTP.get(url, allow_redirects=True, timeout=15)
        final = r.url or url
    except Exception:
        return None
    p = urlparse(final)
    if "login" in p.path:
        nxt = parse_qs(p.query).get("next")
        if nxt:
            return "https://www.instagram.com" + unquote(nxt[0])
    return final


# ───────────────────────── تيك توك: معلومات الحساب ─────────────────────────
def tt_fetch_tikwm(username):
    """مصدر بديل (تجريبي) لما تيك توك يحظر الجلب المباشر: خدمة tikwm."""
    r = HTTP.get("https://www.tikwm.com/api/user/info", params={"unique_id": username}, timeout=25)
    js = r.json()
    if js.get("code") != 0:
        raise RuntimeError(js.get("msg") or "tikwm user/info error")
    d = js.get("data") or {}
    user = d.get("user")
    if not user:
        raise RuntimeError("tikwm: no user")
    return {"status": "ok", "code": 0, "user": user, "stats": d.get("stats") or {}, "username": username,
            "source": "tikwm"}


def tt_fetch_profile(username):
    try:
        return _tt_html_profile(username)
    except Blocked as first:
        try:
            return tt_fetch_tikwm(username)
        except Exception as e2:
            log.info("tikwm user/info فشل: %s", e2)
            raise first


def _tt_html_profile(username):
    r = HTTP.get(f"https://www.tiktok.com/@{username}", timeout=25,
                 headers={"Accept": "text/html,application/xhtml+xml"})
    if r.status_code in (403, 429):
        raise Blocked(f"HTTP {r.status_code}")
    html = r.text or ""
    detail = None
    m = re.search(r'<script[^>]*id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            data = json.loads(m.group(1))
            detail = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail")
        except ValueError:
            detail = None
    if detail is None:
        m = re.search(r'<script[^>]*id="SIGI_STATE"[^>]*>(.*?)</script>', html, re.S)
        if m:
            try:
                data = json.loads(m.group(1))
                um = data.get("UserModule") or {}
                users, stats = um.get("users") or {}, um.get("stats") or {}
                key = next((k for k in users if k.lower() == username.lower()), None)
                if key:
                    detail = {"statusCode": 0, "userInfo": {"user": users[key], "stats": stats.get(key) or {}}}
                else:
                    detail = {"statusCode": 10202, "userInfo": {}}
            except ValueError:
                detail = None
    if detail is None:
        raise Blocked("no data (captcha?)")
    code = to_int(detail.get("statusCode"))
    info = detail.get("userInfo") or {}
    user = info.get("user")
    stats = info.get("stats") or {}
    if not stats and isinstance(info.get("statsV2"), dict):
        stats = {k: to_int(v) for k, v in info["statsV2"].items()}
    if user:
        return {"status": "ok", "code": code, "user": user, "stats": stats, "username": username}
    st = {10202: "notfound", 10221: "unavailable", 10223: "banned", 10222: "private"}.get(code)
    if st:
        return {"status": st, "code": code, "username": username}
    raise RuntimeError(f"تيك توك رجّع كود غير معروف: {code}")


def yk(d, key):
    """نعم/لا إذا الحقل واصل، وإلا «غير معروف» (ما نقول «لا» لشي ما وصلنا)."""
    return yn(d.get(key)) if key in d else "غير معروف"


def nk(d, *keys):
    for k in keys:
        if d.get(k) is not None:
            return num(d[k])
    return "غير معروف"


def tk(d, key):
    if d.get(key) is None:
        return "غير معروف"
    return fmt_ts(d[key], "لم يُعدَّل")


def tt_render(res, brand):
    st, uname, code = res["status"], res["username"], res.get("code")
    if st == "notfound":
        return f"{RLM}❌ {utag(uname)} غير موجود على تيك توك\nاليوزر غلط أو الحساب انحذف."
    if st == "unavailable":
        return (f"{RLM}🚫 {utag(uname)} مو ظاهر على تيك توك\n"
                "الحالة: مبند (محظور) أو موقف تنشيطه أو محذوف — تيك توك يرجّع نفس الرد "
                f"للحالات هذي ولا يفرّق بينها علناً. (كود {ltr(code)})")
    if st == "banned":
        return f"{RLM}🚫 {utag(uname)} حسابه مبند (محظور) حسب رد تيك توك (كود {ltr(code)})"
    if st == "private":
        return f"{RLM}🔒 {utag(uname)} حساب خاص"
    u, s = res["user"], res["stats"]
    pt = u.get("profileTab") or {}
    cu = u.get("commerceUserInfo") or {}
    ct = to_int(u.get("createTime"))
    if ct > 0:
        created = fmt_ts(ct)
    else:
        try:
            created = fmt_ts(int(u.get("id")) >> 32) + " (تقريبي من المعرف)"
        except Exception:
            created = "غير معروف"
    bio = (u.get("signature") or "").strip()
    link = (u.get("bioLink") or {}).get("link") or "None"
    lines = [
        "🔒 الحساب فعّال (خاص)" if u.get("privateAccount") else "✅ الحساب فعّال",
        f"اسم المستخدم: {u.get('uniqueId') or uname}",
        f"المعرف: {u.get('id') or 'غير معروف'}",
        f"الاسم: {u.get('nickname') or '—'}",
        f"المتابعين: {nk(s, 'followerCount')}",
        f"يتابع: {nk(s, 'followingCount')}",
        f"الأصدقاء: {nk(s, 'friendCount')}",
        f"الإعجابات: {nk(s, 'heartCount', 'heart')}",
        f"الفيديوهات: {nk(s, 'videoCount')}",
        f"تاريخ الإنشاء: {created}",
        f"تعديل اليوزر: {tk(u, 'uniqueIdModifyTime')}",
        f"تعديل الاسم: {tk(u, 'nickNameModifyTime')}",
        f"الدولة: {country_text(u.get('region'))}",
        f"• {brand}",
        f"اللغة: {lang_text(u.get('language'))}",
        f"حساب موثق: {yk(u, 'verified')}",
        f"إعدادات التحميل: {setting_text(u.get('downloadSetting'))}",
        f"حساب خاص: {yk(u, 'privateAccount')}",
        f"حساب سري: {yk(u, 'secret')}",
        f"يمتلك متجر: {yk(cu, 'commerceUser')}",
        f"يبيع على تيك توك: {yk(u, 'ttSeller')}",
        f"إظهار المتابعين: {visibility_text(u.get('followingVisibility'))}",
        f"إعدادات الدويتو: {setting_text(u.get('duetSetting'))}",
        f"إعدادات النشر: {setting_text(u.get('stitchSetting'))}",
        f"إعدادات التعليقات: {setting_text(u.get('commentSetting'))}",
        f"حساب منظمة: {yk(u, 'isOrganization')}",
        f"علاقة الحساب: {u.get('relation', 'غير معروف')}",
        f"المفضلة مفتوحة: {yk(u, 'openFavorite')}",
        f"حظر التضمين: {yk(u, 'isEmbedBanned')}",
        "• إعدادات الملف الشخصي",
        f"عرض الموسيقى: {yk(pt, 'showMusicTab')}",
        f"عرض الأسئلة: {yk(pt, 'showQuestionTab')}",
        f"عرض القوائم: {yk(pt, 'showPlayListTab')}",
        f"اقتراح ربط حساب: {yk(u, 'suggestAccountBind')}",
        f"توسيع القوائم: {yk(u, 'canExpPlaylist')}",
        f"إذن التضمين: {yk(u, 'profileEmbedPermission')}",
        f"متوافق FTC: {yk(u, 'ftc')}",
        f"حساب إعلانات وهمي: {yk(u, 'isADVirtual')}",
        f"البايو: ({bio})",
        f"الرابط في البايو: ({link})",
    ]
    if res.get("source") == "tikwm":
        lines.append("ℹ️ البيانات من مصدر بديل (تيك توك حاظر الجلب المباشر) فبعض الحقول تظهر «غير معروف».")
    return "\n".join(lines)


LRM, FSI, PDI, RLM = "\u200e", "\u2068", "\u2069", "\u200f"


def render_list(title, rows, who=None, links=False, total=None, note="", intro=""):
    """قائمة حسابات بتنسيق ثابت الاتجاه: كل صف «LRM رقم. @يوزر — اسم» (يسار→يمين دايماً)، والاسم معزول (FSI/PDI)
    حتى ما يخرّب الترتيب لما يختلط عربي/انجليزي/روسي/ايموجي. العنوان جملة عربية عادية، واليوزر داخلها بـ LRM
    (بدونه يتقلب لـ «user@»). {who} بالعنوان يتبدّل باليوزر. intro = سطور شرح فوق القائمة. الروابط للقوائم القصيرة بس."""
    tag = utag(who) if who else ""
    head = title.replace("{who}", tag) if "{who}" in title else f"{title} {tag}".rstrip()
    shown = len(rows) if not total or total == len(rows) else f"{len(rows)} من {total}"
    lines = [f"{head} — {shown}:" if "{who}" in title else f"{head} ({shown}):"]
    if intro:
        lines.append(intro)
        lines.append("")
    for i, r in enumerate(rows, 1):
        nm = f" — {iso(str(r['name'])[:22])}" if r.get("name") else ""
        lock = " 🔒" if r.get("private") else ""
        lines.append(f"{LRM}{i}. @{r['username']}{nm}{lock}")
        if links:
            lines.append(f"{LRM}instagram.com/{r['username']}")
    if note:
        lines.append(note)
    return "\n".join(lines)


# ───────────────────────── انستا: مساعدات ─────────────────────────
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def code_to_pk(code):
    n = 0
    for ch in code[:11]:
        n = n * 64 + B64.index(ch)
    return n


def head_size(url):
    try:
        r = HTTP.head(url, allow_redirects=True, timeout=8)
        v = r.headers.get("Content-Length")
        return int(v) if v and str(v).isdigit() else None
    except Exception:
        return None


def download_file(url, dest, max_bytes):
    with HTTP.get(url, stream=True, timeout=(10, 40)) as r:
        r.raise_for_status()
        total = r.headers.get("Content-Length")
        if total and str(total).isdigit() and int(total) > max_bytes:
            raise TooBig()
        size = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(256 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_bytes:
                    raise TooBig()
                f.write(chunk)
    return Path(dest)


def _ig_single(m):
    if m.get("media_type") == 2 and m.get("video_versions"):
        v = sorted(m["video_versions"],
                   key=lambda x: -(to_int(x.get("width")) * to_int(x.get("height"))))[0]
        return {"kind": "video", "src": "url", "url": v.get("url"), "label": "",
                "q": min(to_int(v.get("width")), to_int(v.get("height")))}
    cands = (m.get("image_versions2") or {}).get("candidates") or []
    if cands:
        c = sorted(cands, key=lambda x: -to_int(x.get("width")))[0]
        return {"kind": "photo", "src": "url", "url": c.get("url"), "label": "", "q": 0}
    return None


def build_ig_plan(item):
    mt = item.get("media_type")
    user = (item.get("user") or {}).get("username") or ""
    cap = ((item.get("caption") or {}).get("text") or "").strip().replace("\n", " ")
    title = ("@" + user if user else "منشور انستا") + (f" — {cap[:50]}" if cap else "")
    if mt == 8:
        items = []
        for i, m in enumerate(item.get("carousel_media") or [], 1):
            it = _ig_single(m)
            if it and it.get("url"):
                it["label"] = ("فيديو " if it["kind"] == "video" else "صورة ") + str(i)
                items.append(it)
        if not items:
            raise ValueError("carousel empty")
        return {"mode": "pick", "title": title, "items": items}
    if mt == 2:
        seen, opts = set(), []
        for v in item.get("video_versions") or []:
            w, h = to_int(v.get("width")), to_int(v.get("height"))
            q = min(w, h) if (w and h) else (w or h)
            if q in seen or not v.get("url"):
                continue
            seen.add(q)
            opts.append({"label": f"{q}p" if q else "الأصلية", "q": q, "kind": "video",
                         "src": "url", "url": v["url"]})
        if not opts:
            raise ValueError("no video versions")
        opts.sort(key=lambda o: -o["q"])
        for o in opts:
            o["size"] = head_size(o["url"])
        return {"mode": "quality", "title": title, "duration": item.get("video_duration"), "options": opts}
    it = _ig_single(item)
    if not it or not it.get("url"):
        raise ValueError("no media")
    it["label"] = "الصورة الأصلية"
    return {"mode": "quality", "title": title, "options": [it]}


def norm_story(it):
    taken = to_int(it.get("taken_at"))
    pk = str(it.get("pk") or str(it.get("id", "")).split("_")[0])
    if it.get("media_type") == 2 and it.get("video_versions"):
        return {"kind": "video", "src": "url", "url": it["video_versions"][0].get("url"), "pk": pk,
                "taken_at": taken, "duration": it.get("video_duration")}
    cands = (it.get("image_versions2") or {}).get("candidates") or []
    if cands:
        return {"kind": "photo", "src": "url", "url": cands[0].get("url"), "pk": pk,
                "taken_at": taken, "duration": None}
    return None


def username_state(cl, username):
    """هل اليوزر محجوز؟  'taken' / 'free' / None (ما قدرنا نعرف)."""
    js = None
    try:
        fn = getattr(cl, "check_username", None)
        if fn:
            js = fn(username)
        else:
            js = cl.private_request("users/check_username/",
                                    {"username": username, "_uuid": getattr(cl, "uuid", "")},
                                    with_signature=False)
    except Exception:
        js = getattr(cl, "last_json", None)
    if not isinstance(js, dict):
        return None
    if js.get("available") is True:
        return "free"
    if js.get("available") is False or "taken" in str(js.get("error_type") or ""):
        return "taken"
    return None


def ig_status_message(username, state):
    if state == "taken":
        return (f"{RLM}🚫 {utag(username)} مو ظاهر على انستا لكن اليوزر محجوز\n"
                "يعني الحساب موجود وغالباً مبند أو موقف تنشيطه — انستا ما يفرّق بين الحالتين علناً.")
    if state == "free":
        return f"{RLM}❌ {utag(username)} غير موجود — اليوزر متاح (ما فيه حساب بهذا الاسم أو انحذف نهائياً)."
    return (f"{RLM}❌ {utag(username)} ما ظهر على انستا — ممكن غير موجود أو مبند أو موقف تنشيطه "
            "(ما قدرت أتأكد أي حالة بالضبط).")


def ig_render(u, brand):
    atype = {1: "شخصي", 2: "تجاري", 3: "صانع محتوى"}.get(u.get("account_type"))
    if not atype:
        atype = "تجاري/احترافي" if u.get("is_business") else "شخصي"
    lines = [
        "🔒 الحساب فعّال (خاص)" if u.get("is_private") else "✅ الحساب فعّال (عام)",
        f"اسم المستخدم: {u.get('username')}",
        f"المعرف: {u.get('pk') or u.get('pk_id')}",
        f"الاسم: {u.get('full_name') or '—'}",
        f"المتابعين: {num(u.get('follower_count'))}",
        f"يتابع: {num(u.get('following_count'))}",
        f"المنشورات: {num(u.get('media_count'))}",
        f"حساب موثق: {yn(u.get('is_verified'))}",
        f"حساب خاص: {yn(u.get('is_private'))}",
        f"نوع الحساب: {atype}",
    ]
    if u.get("category"):
        lines.append(f"التصنيف: {u['category']}")
    lines += [
        f"• {brand}",
        f"البايو: ({(u.get('biography') or '').strip()})",
        f"الرابط في البايو: ({u.get('external_url') or 'None'})",
    ]
    return "\n".join(lines)


# ───────────────────────── yt-dlp (تيك توك + احتياط انستا) ─────────────────────────
def _ytdlp():
    try:
        import yt_dlp
        return yt_dlp
    except ImportError:
        raise MissingLib("yt-dlp")


def ytdlp_info(url, cookiefile=None):
    yt = _ytdlp()
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True,
            "socket_timeout": 25}
    if cookiefile and Path(cookiefile).exists():
        opts["cookiefile"] = str(cookiefile)
    with yt.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def ytdlp_options(info):
    dur = info.get("duration") or 0
    best = {}
    for f in info.get("formats") or []:
        vcodec = (f.get("vcodec") or "").lower()
        acodec = (f.get("acodec") or "").lower()
        if vcodec == "none" or acodec == "none":
            continue
        note = ((f.get("format_note") or "") + " " + str(f.get("format_id") or "")).lower()
        wm = "watermark" in note
        hevc = vcodec.startswith(("h265", "hevc", "hev1", "hvc1")) or "bytevc1" in note or "bytevc1" in vcodec
        h, w = to_int(f.get("height")), to_int(f.get("width"))
        q = min(h, w) if (h and w) else (h or w)
        score = (0 if wm else 2) + (0 if hevc else 1)
        tbr = f.get("tbr") or 0
        cur = best.get(q)
        if cur is None or (score, tbr) > (cur["score"], cur["tbr"]):
            size = f.get("filesize") or f.get("filesize_approx")
            if not size and tbr and dur:
                size = int(tbr * 1000 / 8 * dur)
            best[q] = {"score": score, "tbr": tbr, "q": q, "wm": wm,
                       "format_id": f.get("format_id"), "size": size}
    opts = []
    for q in sorted(best, reverse=True):
        b = best[q]
        label = (f"{q}p" if q else "الأصلية") + (" 💧علامة مائية" if b["wm"] else "")
        opts.append({"label": label, "q": q, "size": b["size"], "format_id": b["format_id"],
                     "kind": "video", "src": "ytdlp"})
    if not opts:
        opts = [{"label": "الأفضل", "q": 0, "size": None, "format_id": None, "kind": "video", "src": "ytdlp"}]
    return opts


def plan_from_ytdlp(url, cookiefile=None):
    info = ytdlp_info(url, cookiefile)
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((e for e in info["entries"] if e), info)
    who = info.get("uploader") or info.get("channel") or ""
    desc = (info.get("title") or info.get("description") or "").strip().replace("\n", " ")
    title = (f"@{who}" if who else "فيديو") + (f" — {desc[:50]}" if desc else "")
    opts = ytdlp_options(info)
    for o in opts:
        o["page_url"] = url
    return {"mode": "quality", "title": title, "duration": info.get("duration"), "options": opts}


def ytdlp_download(url, format_id, outdir, max_bytes, cookiefile=None):
    yt = _ytdlp()
    outdir = Path(outdir)

    def run(fmt):
        opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "format": fmt,
                "outtmpl": str(outdir / "%(id)s.%(ext)s"), "socket_timeout": 30, "retries": 3,
                "max_filesize": max_bytes}
        if cookiefile and Path(cookiefile).exists():
            opts["cookiefile"] = str(cookiefile)
        with yt.YoutubeDL(opts) as ydl:
            ydl.download([url])

    try:
        run(format_id or "best[ext=mp4]/best")
    except Exception:
        if not format_id:
            raise
        run("best[ext=mp4]/best")
    files = [f for f in outdir.iterdir() if f.suffix.lower() in (".mp4", ".mov", ".m4v", ".webm", ".mkv")]
    if not files:
        raise RuntimeError("no file downloaded")
    return sorted(files, key=lambda p: p.stat().st_mtime)[-1]


def write_cookiefile(sessionid, uid=""):
    try:
        exp = int(time.time()) + 365 * 86400
        lines = ["# Netscape HTTP Cookie File"]
        for name, val in (("sessionid", sessionid), ("ds_user_id", uid)):
            if val:
                lines.append(f".instagram.com\tTRUE\t/\tTRUE\t{exp}\t{name}\t{val}")
        COOKIES_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            os.chmod(COOKIES_PATH, 0o600)
        except Exception:
            pass
        return COOKIES_PATH
    except Exception:
        return None


def item_key(it):
    """نوع الخدمة لحساب سعر عنصر تحميل."""
    if it.get("story"):
        return "story"
    if it.get("kind") == "photo":
        return "photo"
    q = to_int(it.get("q"))
    if q and q <= 480:
        return "video_sd"
    if q and q > 720:
        return "video_fhd"
    return "video_hd"


AI_TRIGGERS = ("اسأل", "سؤال", "ايجة", "ايجه", "إيجة", "إيجه", "ayja")


# ───────────────────────── البوت ─────────────────────────
class Ctx:
    __slots__ = ("thread_id", "uid", "username")

    def __init__(self, thread_id, uid, username):
        self.thread_id, self.uid, self.username = thread_id, uid, username


class Bot:
    def __init__(self, cl, cfg):
        self.cl = cl
        self.cfg = cfg
        self.my_pk = str(getattr(cl, "user_id", "") or "")
        self.my_username = getattr(cl, "username", "") or ""
        self.target_name = cfg["follow_username"].strip().lstrip("@")
        self.target_pk = None
        self.brand = cfg.get("brand") or ("@" + self.target_name)
        self.max_bytes = int(cfg["max_video_mb"]) * 1024 * 1024
        self.ttl = int(cfg["pending_ttl_min"]) * 60
        self.follow_cache = {}
        self._flcache = {}
        self._fo_cache = {}
        self._owner_info = (0.0, {})
        self.pending = {}
        self.rate = {}
        self.seen = OrderedDict()
        self.approved = set()
        self.watermark = 0
        self.cycle = 0
        self.cookiefile = None
        self.names_exp = 0
        # ← المكونات الإضافية (igbot.py يركّبها)
        from igcommon import InlineExecutor
        self.dedup = Dedup(enabled=bool(cfg.get("anti_dup", True)))
        self.executor = InlineExecutor()
        self.heavy = self.executor          # مسار الأعمال الثقيلة (يتفصل بـ attach)
        self.media_cl = None                # عميل مخصص لرفع الملفات (اختياري)
        self.last_activity = 0.0
        self._pend_lock = threading.Lock()   # طلبات الرسائل (pending inbox) تنجلب بالخلفية
        self._pend_busy, self._pend_ready = False, None
        self._saved_state = None
        self._slow_logged = 0.0
        self._top_ts = 0
        self.eco = self.ui = self.groups = self.ai = None
        self.persona = ""
        self.character = ""
        self._dm_photo = {}      # pk -> (ts, (mime, bytes)) آخر صورة أرسلها العضو (5 دقايق)
        self._img_last, self._img_day = {}, {}
        self.welcomed = set()
        self.dm_threads = {}
        self.dm_enabled = str(cfg.get("mode", "both")).lower() != "groups"
        self.groups_enabled = str(cfg.get("mode", "both")).lower() != "dm"
        self._tick_at = 0.0

    def attach(self, eco=None, ui=None, groups=None, ai=None, executor=None, persona="",
               heavy=None, media_cl=None, character=None):
        self.eco, self.ui, self.groups, self.ai = eco, ui, groups, ai
        if executor is not None:
            self.executor = executor
        self.heavy = heavy if heavy is not None else self.executor
        if media_cl is not None:
            self.media_cl = media_cl
        self.persona = persona or ""
        self.character = load_character() if character is None else (character or "")

    @property
    def owner_pk(self):
        return self.target_pk

    @property
    def owner_username(self):
        return self.target_name

    def is_login_required(self, e):
        return is_login_required(e)

    def is_throttled(self, e):
        return is_throttled(e)

    def is_not_found(self, e):
        return is_not_found(e)

    # ── وصول للـ API
    @property
    def rank_token(self):
        return f"{self.my_pk}_{getattr(self.cl, 'uuid', '')}"

    def api(self, endpoint, params=None, data=None):
        if data is not None:
            return self.cl.private_request(endpoint, data=data, params=params)
        return self.cl.private_request(endpoint, params=params)

    def fetch_threads(self, pending=False):
        if pending:
            js = self.api("direct_v2/pending_inbox/", {"persistentBadging": "true", "use_unified_inbox": "true"})
        else:
            js = self.api("direct_v2/inbox/", {"visual_message_return_type": "unseen",
                                               "thread_message_limit": "10", "persistentBadging": "true",
                                               "limit": "20", "is_prefetching": "false"})
        return ((js or {}).get("inbox") or {}).get("threads") or []

    # ── إرسال
    def send_text(self, thread_id, text, limit=450):
        parts = chunk_text(text, limit)
        for i, part in enumerate(parts):
            part = self.dedup.vary(thread_id, part)
            try:
                self.cl.direct_answer(int(thread_id), part)
            except Exception as e:
                log.warning("فشل إرسال رسالة: %s", e)
            if i + 1 < len(parts):                  # فاصل بين الأجزاء فقط (مو بعد آخر رسالة)
                time.sleep(random.uniform(0.3, 0.7))

    def send_file(self, thread_id, path, kind):
        cl = self.media_cl or self.cl       # الرفع بعميل مستقل: قفله ما يوقف الفحص والردود
        fn = cl.direct_send_video if kind == "video" else cl.direct_send_photo
        fn(Path(path), thread_ids=[int(thread_id)])

    def copy_media(self, thread_id, url, kind, max_mb=45):
        """ينزّل مرفق (رابط CDN) ويرفعه لمحادثة ثانية. يرجع True إذا انرفع."""
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        path = TMP_DIR / f"fwd_{int(time.time() * 1000)}_{random.randint(0, 9999)}.{'mp4' if kind == 'video' else 'jpg'}"
        try:
            download_file(url, path, int(max_mb) * 1024 * 1024)
            self.send_file(thread_id, path, kind)
            return True
        except TooBig:
            return False
        finally:
            try:
                path.unlink()
            except OSError:
                pass

    def approve(self, thread_id):
        """قبول طلب الرسالة (الإنبوكس المعلّق) عشان الردود توصل."""
        self.approved.add(thread_id)
        try:
            fn = getattr(self.cl, "direct_request_approve", None) or getattr(self.cl, "direct_thread_approve", None)
            if fn:
                fn(int(thread_id))
            else:
                self.cl.private_request(f"direct_v2/threads/{thread_id}/approve/",
                                        {"_uuid": getattr(self.cl, "uuid", "")})
        except Exception as e:
            log.debug("approve failed: %s", e)

    # ── تشغيل
    def _whoami(self):
        try:
            return self.api(f"users/{self.my_pk}/info/")["user"]["username"]
        except Exception:
            return ""

    def startup(self):
        self.my_pk = str(getattr(self.cl, "user_id", "") or self.my_pk)
        self.my_username = getattr(self.cl, "username", "") or self._whoami()
        log.info("✅ دخلت بحساب: @%s (%s)", self.my_username, self.my_pk)
        saved_pk = ""
        try:
            saved_pk = str(json.loads(STATE_PATH.read_text("utf-8")).get("target_pk") or "")
        except Exception:
            pass
        try:
            js = self.api(f"users/{self.target_name.lower()}/usernameinfo/")
            self.target_pk = str((js.get("user") or {}).get("pk"))
        except Exception as e:
            if is_login_required(e) or is_throttled(e):
                raise
            if not saved_pk:
                raise SystemExit(f"❌ ما لقيت حساب المتابعة @{self.target_name} — تأكد من follow_username ({e})")
            # اليوزر تغيّر؟ نعتمد على المعرّف المحفوظ (pk) ونجيب اليوزر الجديد منه
            self.target_pk = saved_pk
            log.info("اليوزر @%s ما انلقى — أستخدم المعرّف المحفوظ %s", self.target_name, saved_pk)
        self.save_state()
        self.refresh_names(force=True)
        if self.target_pk == self.my_pk:
            log.info("🔒 شرط المتابعة: حساب البوت نفسه هو @%s", self.target_name)
        else:
            try:
                self.api(f"friendships/{self.target_pk}/followers/",
                         {"count": "1", "search_surface": "follow_list_page", "rank_token": self.rank_token})
                log.info("🔒 شرط المتابعة: فحص متابعين @%s", self.target_name)
            except Exception as e:
                log.warning("⚠️ ما اقدر اقرأ متابعين @%s (%s) — خلّه حساب عام أو خلّ حساب البوت يتابعه، "
                            "أو استخدم سيشن @%s نفسه", self.target_name, e, self.target_name)
        if self.cfg.get("sessionid"):
            self.cookiefile = write_cookiefile(self.cfg["sessionid"], self.my_pk)
        self.baseline()
        log.info("المالك (حسابك الشخصي) = @%s [%s] — هو الأدمن الدائم وأوامر المتابعة تشتغل عليه", self.target_name, self.target_pk)
        if self.target_name.lower() == "v6il9v" and not os.environ.get("FOLLOW_USERNAME"):
            log.warning("⚠️ follow_username الافتراضي (V6IL9V) — اضبط FOLLOW_USERNAME على يوزر حسابك الشخصي بـ Railway")
        if self.eco and self.target_pk:
            self.eco.add_free(self.target_pk)
        if self.ui:
            self.ui.owner_pk = self.target_pk
        if self.groups:
            self.groups.startup()

    def baseline(self):
        newest = 0
        for pending in (False, True):
            try:
                for t in self.fetch_threads(pending):
                    for it in t.get("items") or []:
                        newest = max(newest, to_int(it.get("timestamp")))
            except Exception as e:
                if not pending:
                    raise
                log.debug("pending inbox: %s", e)
        saved = 0
        try:
            saved = to_int(json.loads(STATE_PATH.read_text("utf-8")).get("watermark"))
        except Exception:
            pass
        if saved:
            self.watermark = max(saved, newest - 3 * 3600 * 1_000_000)
        else:
            self.watermark = newest

    def save_state(self):
        snap = (self.watermark, self.target_pk)
        if snap == self._saved_state:                       # كل دورة (~كل ثانية): لا نكتب ملف إذا ما تغيّر شي
            return
        try:
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps({"watermark": self.watermark, "target_pk": self.target_pk}), encoding="utf-8")
            tmp.replace(STATE_PATH)
            self._saved_state = snap
        except Exception:
            pass

    def relogin(self):
        sid = self.cfg.get("sessionid")
        if not sid:
            return False
        try:
            self.cl.login_by_sessionid(sid)
            self.fetch_threads(False)
            return True
        except Exception as e:
            log.error("إعادة الدخول فشلت: %s", e)
            return False

    def run(self):
        backoff = 0
        while True:
            try:
                self.poll_once()
                backoff = 0
            except KeyboardInterrupt:
                raise
            except Exception as e:
                if is_login_required(e):
                    log.error("⚠️ الجلسة انتهت، أحاول أرجع أدخل...")
                    if not self.relogin():
                        log.error("❌ ما قدرت أرجع أدخل. حدّث السيشن ايدي بـ config.json وشغّل من جديد.")
                        return
                elif is_throttled(e):
                    wait = min(600, 120 * (backoff + 1))
                    backoff += 1
                    log.warning("⏳ انستا حاد الطلبات، أنتظر %s ثانية", wait)
                    time.sleep(wait)
                    continue
                else:
                    log.exception("خطأ بالفحص")
                    time.sleep(10)
            time.sleep(self.poll_delay())

    def poll_delay(self):
        """سريع وقت النشاط (بعد آخر رسالة)، وهادي وقت الخمول."""
        active = time.time() - self.last_activity < float(self.cfg.get("fast_window_seconds") or 90)
        base = float(self.cfg.get("poll_fast_seconds") or 1.5) if active else float(self.cfg.get("poll_seconds") or 4)
        return base + random.uniform(0, min(0.5, base * 0.25))

    # ── الفحص
    def _pending_kick(self):
        """جلب طلبات الرسائل بالخلفية: طلب شبكة إضافي ما يؤخّر الدورة الرئيسية (النتيجة تنضم للدورة اللي بعدها)."""
        with self._pend_lock:
            if self._pend_busy:
                return
            self._pend_busy = True

        def job():
            res = None
            try:
                res = self.fetch_threads(True)
            except Exception as e:
                if is_login_required(e):
                    res = e
                else:
                    log.debug("pending inbox: %s", e)
            with self._pend_lock:
                self._pend_busy = False
                if res is not None:
                    self._pend_ready = res

        self.heavy.submit("bg:pending", job)

    def _pending_take(self):
        with self._pend_lock:
            res, self._pend_ready = self._pend_ready, None
        if isinstance(res, Exception):
            raise res
        return res or []

    def poll_once(self):
        self.cycle += 1
        t0 = time.perf_counter()
        threads = [(t, False) for t in self.fetch_threads(False)]
        t_fetch = time.perf_counter()
        if self.cycle % max(1, int(self.cfg.get("pending_every") or 2)) == 0:
            self._pending_kick()
        threads += [(t, True) for t in self._pending_take()]
        top = max((to_int(it.get("timestamp")) for t, _ in threads for it in (t.get("items") or [])), default=0)
        if top > self._top_ts:
            self._top_ts = top
            self.last_activity = time.time()
        cand, newest = [], 0
        for t, is_pending in threads:
            if t.get("is_group"):
                continue
            for it in t.get("items") or []:
                ts = to_int(it.get("timestamp"))
                newest = max(newest, ts)
                if ts > self.watermark:
                    cand.append((ts, t, it, is_pending))
        cand.sort(key=lambda x: x[0])
        for ts, t, it, is_pending in cand:
            iid = str(it.get("item_id"))
            if iid in self.seen:
                continue
            self.seen[iid] = 1
            while len(self.seen) > 3000:
                self.seen.popitem(last=False)
            self.watermark = max(self.watermark, ts)
            users = t.get("users") or []
            key = "u:" + str((users[0].get("pk") or users[0].get("pk_id") or users[0].get("id")) if len(users) == 1 else t.get("thread_id"))
            self.executor.submit(key, self._safe_handle, t, it, is_pending)
        self.watermark = max(self.watermark, newest)
        t_dm = time.perf_counter()
        # الكروبات بعد ما انرسلت رسائل الخاص للعمال (معالجة الكروب ما تأخّر ردود الخاص)
        if self.groups and self.groups_enabled:
            for flag in (False, True):
                batch = [t for t, p in threads if p == flag and t.get("is_group")]
                if batch:
                    try:
                        self.groups.process_threads(batch, is_pending=flag)
                    except Exception as e:
                        if is_login_required(e) or is_throttled(e):
                            raise
                        log.exception("خطأ بمعالجة الكروبات")
        t_groups = time.perf_counter()
        now = time.time()
        for k in [k for k, v in list(self.pending.items()) if v["exp"] < now]:
            self.pending.pop(k, None)
        self.save_state()
        self.housekeeping()
        t_end = time.perf_counter()
        limit = float(self.cfg.get("slow_cycle_seconds") or 0)
        if limit and t_end - t0 > limit and now - self._slow_logged > 30:
            self._slow_logged = now
            log.warning("🐢 دورة فحص بطيئة %.1fث — جلب الإنبوكس %.1f | رسائل الخاص %.1f | الكروبات %.1f | مهام %.1f "
                        "(إذا الجلب هو الكبير: بطء شبكة/تأخير طلبات ig_delay)",
                        t_end - t0, t_fetch - t0, t_dm - t_fetch, t_groups - t_dm, t_end - t_groups)

    def _safe_handle(self, t, it, is_pending):
        try:
            self.handle(t, it, is_pending)
        except Exception as e:
            if is_login_required(e):
                log.error("⚠️ الجلسة انتهت أثناء المعالجة")
            else:
                log.exception("خطأ بمعالجة رسالة")

    def housekeeping(self):
        """مهام دورية: اقتصاد، مهام الكروبات، إشعارات النقاط."""
        if self.eco:
            try:
                self.eco.maintenance()
            except Exception:
                log.exception("economy maintenance")
        if self.groups and self.groups_enabled:
            try:
                self.groups.tick()
            except Exception as e:
                if is_login_required(e) or is_throttled(e):
                    raise
                log.exception("groups tick")
        if self.eco and time.time() >= self._tick_at:
            self._tick_at = time.time() + 3
            self.flush_notices()

    def flush_notices(self):
        try:
            notes = self.eco.pop_notices(30)
        except Exception:
            return
        for pk, text in notes:
            tid = self.dm_threads.get(str(pk)) or self.eco_thread(pk)
            if tid:
                self.executor.submit("u:" + str(pk), self.send_text, tid, text)

    def eco_thread(self, pk):
        try:
            with self.eco.lock:
                r = self.eco.db.execute("SELECT thread_id FROM dm_threads WHERE pk=?", (str(pk),)).fetchone()
            return str(r[0]) if r else None
        except Exception:
            return None

    def remember_thread(self, pk, thread_id):
        if self.dm_threads.get(pk) == thread_id:
            return
        self.dm_threads[pk] = thread_id
        if self.eco:
            try:
                with self.eco.lock, self.eco.db:
                    self.eco.db.execute("CREATE TABLE IF NOT EXISTS dm_threads(pk TEXT PRIMARY KEY, thread_id TEXT)")
                    self.eco.db.execute("INSERT INTO dm_threads(pk,thread_id) VALUES(?,?) ON CONFLICT(pk) "
                                        "DO UPDATE SET thread_id=excluded.thread_id", (pk, thread_id))
            except Exception:
                log.debug("remember_thread failed", exc_info=True)

    @property
    def memory(self):
        return getattr(self.groups, "memory", None) if self.groups is not None else None

    def parse(self, it):
        """رابط ← نية تحميل. نص ← أمر نقاط أو سؤال ذكاء اصطناعي أو أوامر التحميل. صورة ← vision."""
        if (it.get("item_type") or "") in SKIP_TYPES:
            return None
        if it.get("item_type") == "media" and self.cfg.get("dm_vision", True) and self.ai is not None:
            fn = getattr(self.groups, "_media_target", None)
            kind, url, _ = fn(it) if callable(fn) else (None, "", "")
            if kind == "photo" and url:
                return {"type": "photo", "url": url}
        intent = parse_intent(it)
        if intent and intent["type"] not in ("help", "bare_user", "choice", "done"):
            return intent
        text = it.get("text") if isinstance(it.get("text"), str) else ""
        if text and re.match(vision.IMG_CMD_RE, clean_text(text), flags=re.I | re.S):
            return {"type": "ai", "prompt": clean_text(text)}
        if text:
            low = clean_text(text)
            if self.ui and self.ui.is_command(low):
                return {"type": "points", "text": low}
            toks = low.split(" ", 1)
            if toks[0].lower() in AI_TRIGGERS and len(toks) > 1 and toks[1].strip():
                rest = toks[1].strip()
                if self.ui and self.ui.is_command(rest):
                    return {"type": "points", "text": rest}
                return {"type": "ai", "prompt": rest}
        return intent

    def handle(self, t, it, is_pending):
        if t.get("is_group"):
            return
        users = t.get("users") or []
        if len(users) != 1:
            return
        u = users[0]
        sender = str(it.get("user_id"))
        upk = str(u.get("pk") or u.get("pk_id") or u.get("id") or "")
        if not upk or sender != upk or sender == self.my_pk:
            return
        thread_id = str(t.get("thread_id") or t.get("thread_v2_id") or "")
        uname = u.get("username") or ""
        text = it.get("text") if isinstance(it.get("text"), str) else ""
        if is_pending and thread_id not in self.approved:
            self.approve(thread_id)
        self.remember_thread(upk, thread_id)
        # تصويت سري بالدايركت (ما يحتاج شرط المتابعة)
        if text and self.groups and self.groups_enabled:
            try:
                if self.groups.handle_dm_text(upk, uname, thread_id, text):
                    return
            except Exception as e:
                if is_login_required(e) or is_throttled(e):
                    raise
                log.exception("secret vote")
        if not self.dm_enabled:
            return
        mem = self.memory
        if mem is not None and text:
            try:
                mem.observe(upk, "dm", uname, text)       # تعلّم أسلوبه (نفس نظام الكروب، thread="dm")
            except Exception:
                pass
        intent = self.parse(it)
        if not intent:
            return
        c = Ctx(thread_id, upk, uname)
        log.info("📩 @%s ← %s", c.username, intent["type"])
        self.dispatch(c, intent)

    # ── شرط المتابعة
    def refresh_names(self, force=False):
        """اليوزرات تتغير، فنجيبها من المعرّف (pk) الثابت كل نص ساعة."""
        if not force and time.time() < self.names_exp:
            return
        self.names_exp = time.time() + 1800
        for attr, pk in (("my_username", self.my_pk), ("target_name", self.target_pk)):
            if not pk:
                continue
            try:
                n = (self.api(f"users/{pk}/info/").get("user") or {}).get("username")
                if n:
                    setattr(self, attr, n)
            except Exception as e:
                log.debug("refresh_names %s: %s", attr, e)

    def _follows(self, uid, uname):
        """يرجّع (يتابع المالك؟, يتابع حساب البوت؟) — الاثنين لازم. كلها بالمعرّف مو اليوزر."""
        same = self.target_pk == self.my_pk
        if uid == self.target_pk:
            owner = True
        elif same:
            owner = bool(self.api(f"friendships/show/{uid}/").get("followed_by"))
        else:
            js = self.api(f"friendships/{self.target_pk}/followers/",
                          {"query": uname, "search_surface": "follow_list_page",
                           "enable_groups": "true", "rank_token": self.rank_token})
            owner = any(str(x.get("pk") or x.get("pk_id") or x.get("id")) == uid for x in js.get("users") or [])
        if same:
            return owner, owner
        return owner, bool(self.api(f"friendships/show/{uid}/").get("followed_by"))

    def check_follow(self, uid, uname):
        now = time.time()
        hit = self.follow_cache.get(uid)
        if hit and hit[1] > now:
            return hit[0]
        try:
            res = self._follows(uid, uname)
        except Exception as e:
            log.warning("فشل فحص المتابعة لـ @%s: %s", uname, e)
            return None
        self.follow_cache[uid] = (res, now + (600 if all(res) else 20))
        return res

    def follows_owner(self, uid, uname):
        """هل هذا الحساب يتابع حساب المالك (الشخصي)؟ بكاش 10 دقايق."""
        now = time.time()
        hit = self._fo_cache.get(uid)
        if hit and hit[1] > now:
            return hit[0]
        if uid == self.target_pk:
            res = True
        else:
            js = self.api(f"friendships/{self.target_pk}/followers/",
                          {"query": uname or "", "search_surface": "follow_list_page",
                           "enable_groups": "true", "rank_token": self.rank_token})
            res = any(str(x.get("pk") or x.get("pk_id") or x.get("id")) == uid for x in js.get("users") or [])
        self._fo_cache[uid] = (res, now + (600 if res else 60))
        return res

    def fetch_follow_ex(self, pk, kind, cap):
        """متابعين/متابَعين أي حساب → (قائمة dict, كاملة؟). «كاملة» = انستا نفسه خلّص الصفحات (مو انقطعنا بسبب
        cap أو وقت أو خطأ). هذا اللي كان ينقص: قراءة مقطوعة بصمت كانت تطلع ناس يتابعونك كأنهم «ما يتابعونك».
        كاش 10 دقايق (القراءة المقطوعة بخطأ/وقت ما تنكاش)."""
        key = (str(pk), kind)
        hit = self._flcache.get(key)
        if hit and time.time() - hit[0] < 600:
            users, hcap, done = hit[1], hit[2], hit[3]
            if done or (hcap >= cap and len(users) >= hcap):
                return users[:cap], bool(done and len(users) <= cap)
        users, seen, max_id, done, empties, pages = [], set(), "", False, 0, 0
        t0 = time.time()
        budget = float(self.cfg.get("follow_scan_seconds") or 90)
        while True:
            params = {"count": "200", "search_surface": "follow_list_page", "query": "",
                      "enable_groups": "true", "rank_token": self.rank_token}
            if kind == "following":
                params["includes_hashtags"] = "false"
            if max_id:
                params["max_id"] = max_id
            try:
                js = self.api(f"friendships/{pk}/{kind}/", params) or {}
            except Exception as e:
                if not users:
                    raise                                  # أول صفحة فشلت: الخطأ يوصل للمستخدم (خاص/جلسة/حد طلبات)
                log.warning("قراءة %s انقطعت بعد %d: %s — أعيد مرة", kind, len(users), e)
                time.sleep(1.5)
                try:
                    js = self.api(f"friendships/{pk}/{kind}/", params) or {}
                except Exception as e2:
                    log.warning("قراءة %s انقطعت نهائياً: %s", kind, e2)
                    break
            pages += 1
            new = 0
            for u in js.get("users") or []:
                upk = str(u.get("pk") or u.get("pk_id") or u.get("id") or "")
                if upk and upk not in seen:
                    seen.add(upk)
                    new += 1
                    users.append({"pk": upk, "username": u.get("username"), "full_name": u.get("full_name") or "",
                                  "profile_pic_url": u.get("profile_pic_url") or "", "is_private": u.get("is_private")})
            nxt = str(js.get("next_max_id") or "")
            if not nxt:
                done = True
                break
            empties = 0 if new else empties + 1
            if len(users) >= cap or nxt == max_id or empties >= 3 or pages >= 600 or time.time() - t0 > budget:
                break
            max_id = nxt
            time.sleep(random.uniform(0.25, 0.5))
        if done or len(users) >= cap:
            self._flcache[key] = (time.time(), users, cap, done)
        return users[:cap], bool(done and len(users) <= cap)

    def fetch_follow(self, pk, kind, cap):
        return self.fetch_follow_ex(pk, kind, cap)[0]

    def follow_list_ex(self, kind):
        """متابعين/متابَعين حساب المالك → (قائمة, كاملة؟)."""
        return self.fetch_follow_ex(self.target_pk, kind, int(self.cfg.get("follow_scan_max") or 20000))

    def follow_list(self, kind):
        """متابعين/متابَعين حساب المالك كاملين قدر الإمكان."""
        return self.follow_list_ex(kind)[0]

    def follows_account(self, target_pk, uid, uname):
        """هل الحساب uid يتابع الحساب target_pk؟ فحص مباشر بالمعرّف (بحث باليوزر بين متابعي الهدف).
        True/False، أو None إذا ما قدرت أتأكد. كاش 10 دقايق."""
        cache = self.__dict__.setdefault("_vcache", {})
        key = (str(target_pk), str(uid))
        hit = cache.get(key)
        if hit and hit[1] > time.time():
            return hit[0]
        try:
            js = self.api(f"friendships/{target_pk}/followers/",
                          {"query": uname or "", "search_surface": "follow_list_page",
                           "enable_groups": "true", "rank_token": self.rank_token})
        except Exception as e:
            log.debug("follows_account فشل @%s: %s", uname, e)
            return None
        res = any(str(x.get("pk") or x.get("pk_id") or x.get("id")) == str(uid) for x in (js or {}).get("users") or [])
        cache[key] = (res, time.time() + 600)
        return res

    def owner_info(self):
        """بيانات حساب المالك (متابعين/يتابع/منشورات) بكاش 10 دقايق."""
        ts, data = self._owner_info
        if data and time.time() - ts < 600:
            return data
        user, _ = self.ig_user(self.target_name)
        self._owner_info = (time.time(), user or {})
        return user or {}

    def send_image(self, thread_id, data):
        """يرسل صورة JPEG (bytes) لمحادثة."""
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        path = TMP_DIR / f"card_{int(time.time() * 1000)}_{random.randint(0, 9999)}.jpg"
        try:
            path.write_bytes(data)
            self.send_file(thread_id, path, "photo")
        finally:
            try:
                path.unlink()
            except OSError:
                pass

    def send_card(self, thread_id, build):
        """يبني بطاقة (build() ترجع bytes) ويرسلها. يرجع True إذا انرسلت؛ أي فشل = False (والنص يكمل)."""
        if not self.cfg.get("cards", True):
            return False
        try:
            self.send_image(thread_id, build())
            return True
        except Exception as e:
            if is_login_required(e):
                raise
            log.warning("البطاقة فشلت، نكمل بالنص: %s", e)
            return False

    def pic_for(self, pk, cached_only=False):
        """رابط صورة حساب (كاش يوم). cached_only=True ما يسوي طلب شبكة (للقوائم)."""
        cache = self.__dict__.setdefault("_pics", {})
        hit = cache.get(str(pk))
        if hit and time.time() - hit[0] < 86400:
            return hit[1]
        if cached_only:
            return ""
        try:
            info = self.cl.user_info(int(pk))
            url = str(getattr(info, "profile_pic_url", "") or "")
            nick = str(getattr(info, "full_name", "") or "")
        except Exception as e:
            if is_login_required(e):
                raise
            url, nick = "", ""
        cache[str(pk)] = (time.time(), url, nick)
        return url

    def nick_for(self, pk):
        """الاسم الظاهر (full_name) من الكاش فقط؛ لو مو موجود نسخنه بالخلفية ونرجع فاضي (ما نبطّئ الرد)."""
        hit = self.__dict__.setdefault("_pics", {}).get(str(pk))
        if hit and time.time() - hit[0] < 86400:
            return hit[2] if len(hit) > 2 else ""
        self._warm_pics([pk])
        return ""

    def who(self, c):
        """«username — nickname» (أو username بس)، مع عزل الاسم من تخبيص العربي/الانجليزي."""
        nick = self.nick_for(c.uid)
        try:
            import cards
            nick = cards.clean(nick)
        except Exception:
            pass
        nick = nick[:22].strip()
        if nick and nick.lower() != str(c.username).lower():
            return f"{c.username} — {FSI}{nick}{PDI}"
        return str(c.username)

    def help_text(self, c):
        return f"{random.choice(HELLOS).format(who=self.who(c))}\n\n{M['help_body']}"

    def _warm_pics(self, pks):
        def run():
            for pk in pks:
                try:
                    self.pic_for(pk)
                except Exception:
                    return
        threading.Thread(target=run, daemon=True).start()

    def send_spec_card(self, thread_id, spec, pk="", username=""):
        """يرسم بطاقة من مواصفات PointsUI/الكروب ويرسلها. الفشل = False والنص يكمل."""
        if not spec:
            return False

        def build():
            import cards
            if spec.get("kind") == "list":
                rows, urls, missing = [], [], []
                for r in spec.get("rows", []):
                    r = dict(r)
                    url = self.pic_for(r.pop("pk", ""), cached_only=True) if r.get("pk") else ""
                    if not url and r.get("pk"):
                        missing.append(r["pk"])
                    r["url"] = url
                    rows.append(r)
                if missing:
                    self._warm_pics(missing[:12])
                imgs = cards.fetch_images([r["url"] for r in rows if r["url"]])
                for r in rows:
                    r["avatar"] = imgs.get(r.pop("url"))
                return cards.list_card(spec.get("title", ""), spec.get("subtitle", ""), rows, brand=self.brand,
                                       note=spec.get("note", ""), empty="ما في أحد")
            url = self.pic_for(pk) if spec.get("me") and pk else ""
            av = cards.fetch_images([url]).get(url) if url else None
            return cards.stat_card(spec.get("title", ""), spec.get("subtitle") or (f"@{username}" if username else ""),
                                   spec.get("stats", ()), spec.get("rows", ()), avatar=av,
                                   initial=(username or "?")[:1], brand=self.brand, note=spec.get("note", ""))
        return self.send_card(thread_id, build)

    def follow_message(self, status):
        self.refresh_names()
        links = []
        if not status[0]:
            links.append(f"👉 https://instagram.com/{self.target_name}")
        if not status[1] and self.target_pk != self.my_pk:
            links.append(f"👉 https://instagram.com/{self.my_username}")
        return M["follow"].format(links="\n".join(links))

    def rate_limited(self, uid):
        dq = self.rate.setdefault(uid, deque())
        now = time.time()
        while dq and now - dq[0] > 600:
            dq.popleft()
        if len(dq) >= 20:
            return True
        dq.append(now)
        return False

    # ── التوجيه
    def dispatch(self, c, intent):
        typ = intent["type"]
        now = time.time()
        pend = self.pending.get(c.uid)
        if pend and pend["exp"] < now:
            self.pending.pop(c.uid, None)
            pend = None
        if typ == "done":
            if pend and pend["kind"] == "follow":
                intent = pend["data"]["intent"]
                typ = intent["type"]
                self.pending.pop(c.uid, None)
                pend = None
            else:
                typ, intent = "help", {"type": "help"}
        actionable = typ not in ("help", "choice")
        if actionable and self.rate_limited(c.uid):
            return self.send_text(c.thread_id, M["rate"])
        allowed = self.check_follow(c.uid, c.username)
        if allowed is None:
            return self.send_text(c.thread_id, M["gate_error"])
        if not all(allowed):
            if actionable:
                self.pending[c.uid] = {"kind": "follow", "data": {"intent": intent}, "exp": now + self.ttl}
            return self.send_text(c.thread_id, self.follow_message(allowed))
        self.welcome(c)
        if typ == "help":
            return self.send_text(c.thread_id, self.help_text(c))
        if typ == "points":
            reply, spec = None, None
            if self.ui:
                ex = getattr(self.ui, "handle_ex", None)
                if callable(ex):
                    reply, spec = ex(c.uid, c.username, intent["text"], where="dm")
                else:
                    reply = self.ui.handle(c.uid, c.username, intent["text"], where="dm")
            if spec:
                self.send_spec_card(c.thread_id, spec, c.uid, c.username)     # صورة + نص (مو بدل بعض)
            return self.send_text(c.thread_id, reply or self.help_text(c))
        # ما بعد هنا: كل شي ثقيل (تحميل/ستوري/بروفايل/ذكاء) يروح للمسار الثقيل،
        # فالنقاط والأوامر السريعة (فوق) ما تنتظر خلف تحميل أبداً، حتى لنفس المستخدم.
        if typ == "ai":
            return self.lane(c, "a", self.start_ai, c, intent["prompt"])
        if typ == "photo":
            return self.lane(c, "a", self.on_photo, c, intent["url"])
        if typ == "choice":
            if not pend:
                return self.send_text(c.thread_id, M["no_pending"])
            return self.lane(c, "h", self.on_choice, c, intent["n"], pend, intent.get("count"))
        if typ in ("ig_media", "ig_share", "tt_video"):
            return self.lane(c, "h", self.start_video, c, intent)
        if typ in ("ig_story", "story_user"):
            return self.lane(c, "h", self.start_stories, c, intent["username"], intent.get("story_id"))
        if typ == "tt_profile":
            return self.lane(c, "h", self.show_tt_profile, c, intent["username"])
        if typ == "ig_profile":
            return self.lane(c, "h", self.show_ig_profile, c, intent["username"])
        if typ == "bare_user":
            self.pending[c.uid] = {"kind": "platform", "data": {"username": intent["username"]},
                                   "exp": now + self.ttl}
            return self.send_text(c.thread_id, M["platform_menu"].format(user=intent["username"]))
        if typ == "unsupported":
            return self.send_text(c.thread_id, M["unsupported_highlights"])

    def lane(self, c, tag, fn, *a):
        """يرسل مهمة ثقيلة للمسار الثقيل (تسلسل لكل مستخدم، وتوازي بين المستخدمين)."""
        self.heavy.submit(f"{tag}:{c.uid}", self._safe_run, fn, *a)

    def _safe_run(self, fn, *a):
        try:
            fn(*a)
        except Exception as e:
            if is_login_required(e):
                log.error("⚠️ الجلسة انتهت أثناء المعالجة")
            else:
                log.exception("خطأ بمهمة ثقيلة")

    # ── نقاط: دفع/استرجاع
    def welcome(self, c):
        if not self.eco or c.uid in self.welcomed:
            return
        self.welcomed.add(c.uid)
        try:
            n = self.eco.grant_welcome(c.uid, c.username)
        except Exception:
            log.exception("welcome")
            return
        if n:
            self.send_text(c.thread_id, M["welcome_pts"].format(n=n))

    def _ref(self, kind, c):
        return f"{kind}:{c.uid}:{time.time_ns()}"

    def can_pay(self, c, item, qty=1):
        """فحص مسبق (بدون خصم) — يرسل رسالة إذا الرصيد ما يكفي."""
        if not self.eco or self.eco.can_afford(c.uid, item, qty):
            return True
        self.send_text(c.thread_id, M["no_funds"].format(cost=self.eco.price(item, c.uid, qty),
                                                        bal=self.eco.balance(c.uid)))
        return False

    def pay(self, c, item, ref, qty=1):
        if not self.eco:
            return True
        ok, cost, bal = self.eco.charge(c.uid, item, ref=ref, qty=qty)
        if not ok:
            self.send_text(c.thread_id, M["no_funds"].format(cost=cost, bal=bal))
        return ok

    def price_tag(self, c, item, qty=1):
        if not self.eco or self.eco.is_free(c.uid):
            return ""
        cost = self.eco.price(item_key(item) if isinstance(item, dict) else item, c.uid, qty)
        return f" — {cost}💰" if cost else ""

    def receipt(self, c, cost):
        if self.eco and cost > 0:
            self.send_text(c.thread_id, M["receipt"].format(cost=cost, bal=self.eco.balance(c.uid)))

    def bill_items(self, c, items, tag):
        """يخصم قبل التحميل. يرجّع (refs, story_cost, total) أو None إذا الرصيد ما يكفي."""
        if not self.eco or self.eco.is_free(c.uid):
            return [None] * len(items), 0, 0
        if items and all(it.get("story") for it in items):
            ref = tag + ":s"
            ok, cost, bal = self.eco.charge(c.uid, "story", ref=ref, qty=len(items))
            if not ok:
                self.send_text(c.thread_id, M["no_funds"].format(cost=cost, bal=bal))
                return None
            return [ref] * len(items), cost, cost
        total = sum(self.eco.price(item_key(it), c.uid) for it in items)
        if self.eco.balance(c.uid) < total:
            self.send_text(c.thread_id, M["no_funds"].format(cost=total, bal=self.eco.balance(c.uid)))
            return None
        refs, paid = [], 0
        for i, it in enumerate(items):
            ref = f"{tag}:{i}"
            ok, cost, bal = self.eco.charge(c.uid, item_key(it), ref=ref)
            if not ok:                              # سباق نادر: رجّع اللي انخصم
                for r in refs:
                    self.eco.refund(c.uid, r)
                self.send_text(c.thread_id, M["no_funds"].format(cost=total, bal=bal))
                return None
            refs.append(ref)
            paid += cost
        return refs, 0, paid

    WARM_DM = ("سايره: طابق طول رسالته وطاقته ولهجته تقريباً، استعمل اللي تعرفه عنه بشكل طبيعي وعابر، "
               "اهتم بيه بصدق وشجّعه بدون استجواب (لا أسئلة متابعة إلا نادراً)، وإذا يبين زعلان خفف المزاح. جاوب بدقة أول. لا تذكر معلومات خاصة بلا داعي.")

    def _dm_system(self, c):
        base = ((self.persona + "\n\n") if self.persona else "")
        if self.character:
            base += self.character + "\n\n"
        if self.cfg.get("tone_guard", True):
            base += tone_guard_text(self.cfg.get("tone_style", "bold"))
        base += "\n\n" + time_block(time.time(), self.cfg.get("tz_offset", 3))
        acct = account_line(self.my_username)
        if acct:
            base += "\n" + acct
        mem = self.memory
        if mem is None:
            return base or None
        out = []
        try:
            st = mem.describe_style(mem.get_profile(c.uid, "dm"))
            facts = mem.get_user_facts(c.uid, "dm", 8)
            rp = mem.rapport(c.uid, "dm")
            if rp:
                out.append(rp)
            alias = mem.get_alias(c.uid)
            if alias:
                out.append(f"لقبه: {alias}")
            if st:
                out.append(f"أسلوبه: {st}")
            if facts:
                out.append("اللي تعرفه عنه: " + " | ".join(facts))
        except Exception:
            pass
        who = f"@{c.username}" + (f"\nعنه:\n  " + "\n  ".join(out) if out else "")
        return base + f"\n\nتحادث بالخاص: {who}\n{self.WARM_DM}"

    def _img_ok(self, uid):
        now = time.time()
        cd = self.cfg.get("img_user_cooldown", 90)
        last = self._img_last.get(uid, 0)
        if now - last < cd:
            return False, f"استنى {int(cd - (now - last)) + 1} ثانية وبعدها اطلب صورة ثانية."
        day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        key = (uid, day)
        if self._img_day.get(key, 0) >= self.cfg.get("img_user_daily", 6):
            return False, "وصلت حد الصور لليوم، باچر نكمل."
        self._img_last[uid] = now
        self._img_day = {k: v for k, v in self._img_day.items() if k[1] == day}
        self._img_day[key] = self._img_day.get(key, 0) + 1
        return True, ""

    def _recent_photo(self, uid):
        hit = self._dm_photo.get(uid)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
        self._dm_photo.pop(uid, None)
        return None

    def on_photo(self, c, url):
        """صورة بالخاص: نحفظها 5 دقايق (للسؤال عنها/تعديلها) ونعلّق عليها."""
        got = vision.fetch_image(url)
        if not got:
            return
        self._dm_photo[c.uid] = (time.time(), got)
        if not self.ai or not self.ai.available() or not self.cfg.get("dm_vision", True):
            return
        mem = self.memory
        hist = mem.dm_recent(c.uid, 6) if mem is not None else []
        ans = self.ai.ask("العضو أرسل لك هالصورة. علّق عليها بإيجاز وبأسلوبك (شنو بيها/رأيك)، بلا أسئلة عرض مساعدة.",
                          system=self._dm_system(c), history=hist, tier=self.cfg.get("ai_tier", "fast"),
                          max_tokens=400, images=[got])
        if ans:
            if mem is not None:
                mem.dm_add(c.uid, "user", "[أرسل صورة]")
                mem.dm_add(c.uid, "assistant", ans)
            self.send_text(c.thread_id, ans)

    def start_ai(self, c, prompt):
        if not self.ai or not self.ai.available():
            return self.send_text(c.thread_id, M["ai_off"])
        mem = self.memory
        norm_p = re.sub(r"[\s!.؟?]+", " ", prompt).strip()
        if mem is not None and norm_p in ("انساني", "انسني", "انسى عني", "امسح معلوماتي", "امسح ذاكرتي", "forget me"):
            mem.forget_user(c.uid)
            soc = getattr(self.groups, "social", None)
            if soc is not None:
                soc.forget_user(c.uid)
            return self.send_text(c.thread_id, "تمام، مسحت كل اللي أعرفه عنك. نبدي من جديد 🤍")
        if mem is not None and norm_p.startswith("تذكر ") and len(norm_p) > 6:
            ok = mem.add_user_fact(c.uid, "dm", norm_p[5:])
            return self.send_text(c.thread_id, "تمام، انحفظت 🤍" if ok else "هذي ما أكدر أحفظها.")
        m_img = re.match(vision.IMG_CMD_RE, prompt.strip(), flags=re.I | re.S)
        if m_img:
            return self.start_image(c, m_img.group(1).strip())
        if mem is not None:
            mem.rapport_note(c.uid, "dm", prompt)
        ref = self._ref("ai", c)
        if not self.pay(c, "ai_dm", ref):
            return
        ans = None
        try:
            photo = self._recent_photo(c.uid)
            kw = {"images": [photo]} if photo else {}
            hist = mem.dm_recent(c.uid, 8) if mem is not None else []
            plan = ai_plan(prompt, {"ai_tier": self.cfg.get("ai_tier", "fast"), "ai_max_tokens": 320,
                                    "smart_mode": self.cfg.get("smart_mode", True)})
            ans = self.ai.ask(prompt, system=self._dm_system(c), history=hist, **plan, **kw)
        except Exception:
            log.exception("ai ask")
        if not ans:
            if self.eco:
                self.eco.refund(c.uid, ref)
            return self.send_text(c.thread_id, M["ai_fail"])
        if mem is not None:
            mem.dm_add(c.uid, "user", prompt)
            mem.dm_add(c.uid, "assistant", ans)
        self.send_text(c.thread_id, ans)

    def start_image(self, c, desc):
        if not getattr(self.ai, "image_available", lambda: False)():
            return self.send_text(c.thread_id, "توليد الصور مو متاح عندي هسه.")
        ok, why = self._img_ok(c.uid)
        if not ok:
            return self.send_text(c.thread_id, why)
        photo = self._recent_photo(c.uid)          # آخر صورة أرسلها هو (تعديلها) — صورته هو بس
        prompt = (desc or "صورة جميلة ومبدعة") + "\nبدون نصوص مكتوبة داخل الصورة إلا إذا طُلب."
        got = self.ai.generate_image(prompt, images=[photo] if photo else None)
        jpg = vision.to_jpeg(got[0], 1536) if got else None
        if not jpg:
            self._img_last.pop(c.uid, None)
            return self.send_text(c.thread_id, "ما كدرت أسوي الصورة هسه (احتمال المفاتيح ما تدعم الصور أو الحصة خلصت).")
        self.send_image(c.thread_id, jpg[1])

    # ── فيديو
    def ig_media_item(self, code):
        pk = code_to_pk(code)
        items = (self.api(f"media/{pk}/info/") or {}).get("items") or []
        if not items:
            raise LookupError("404 media not found")
        if (items[0].get("user") or {}).get("is_private"):
            raise PrivateContent("private account media")
        return items[0]

    def plan_video(self, intent):
        typ = intent["type"]
        if typ == "ig_share":
            real = resolve_share(intent["url"])
            cls = classify_url(real) if real else None
            if not cls or cls[0] != "ig_media":
                raise LookupError("404 share link not media")
            intent, typ = {"type": "ig_media", **cls[1]}, "ig_media"
        if typ == "ig_media":
            try:
                return build_ig_plan(self.ig_media_item(intent["code"]))
            except Exception as e:
                if isinstance(e, PrivateContent) or is_not_found(e) or is_throttled(e):
                    raise
                log.info("API انستا فشل (%s) — أجرب yt-dlp", e)
                url = intent.get("url") or f"https://www.instagram.com/reel/{intent['code']}/"
                return plan_from_ytdlp(url, self.cookiefile)
        return plan_from_ytdlp(intent["url"])

    def start_video(self, c, intent):
        self.send_text(c.thread_id, M["working"])
        try:
            plan = self.plan_video(intent)
        except Exception as e:
            log.warning("تجهيز الفيديو فشل: %s", e)
            return self.send_text(c.thread_id, explain_error(e))
        self.present_plan(c, plan)

    def present_plan(self, c, plan):
        if plan["mode"] == "quality":
            opts = plan["options"]
            if len(opts) == 1:
                self.send_text(c.thread_id, M["one_quality"].format(title=plan["title"]))
                return self.deliver(c, [opts[0]])
            lines = [f"🎬 {plan['title']}"]
            if plan.get("duration"):
                lines.append(f"⏱ المدة: {fmt_dur(plan['duration'])}")
            lines += ["", "اختار الجودة (ارسل الرقم فقط):"]
            for i, o in enumerate(opts, 1):
                size = f" — {fmt_size(o.get('size'))}" if o.get("size") else ""
                lines.append(f"{emoji_num(i)} {o['label']}{size}{self.price_tag(c, o)}")
            self.pending[c.uid] = {"kind": "quality", "data": {"options": opts}, "exp": time.time() + self.ttl}
            return self.send_text(c.thread_id, "\n".join(lines))
        items = plan["items"]
        if len(items) == 1:
            return self.deliver(c, [items[0]])
        lines = [f"📸 {plan['title']} — {len(items)}", ""]
        for i, it in enumerate(items, 1):
            lines.append(f"{emoji_num(i)} {it['label']}")
        if items and items[0].get("story") and self.eco and not self.eco.is_free(c.uid) \
                and self.eco.price("story", c.uid):
            n = min(len(items), int(self.cfg["story_max"]))
            lines.insert(1, f"💰 الواحدة {self.eco.price('story', c.uid)} — الكل ({n}) {self.eco.price('story', c.uid, n)}")
        lines += [f"{emoji_num(0)} الكل (أول {self.cfg['story_max']})", "", "ارسل الرقم فقط"]
        self.pending[c.uid] = {"kind": "pick", "data": {"items": items}, "exp": time.time() + self.ttl}
        self.send_text(c.thread_id, "\n".join(lines))

    def fetch_item(self, it, tmp, idx):
        if it.get("src") == "ytdlp":
            return ytdlp_download(it["page_url"], it.get("format_id"), tmp, self.max_bytes, self.cookiefile)
        ext = ".mp4" if it["kind"] == "video" else ".jpg"
        return download_file(it["url"], Path(tmp) / f"m{idx}{ext}", self.max_bytes)

    def send_media(self, c, path, it):
        try:
            self.send_file(c.thread_id, path, it["kind"])
            return True
        except Exception as e:
            if type(e).__name__ == "ValidationError":
                # الملف انرسل فعلاً، المكتبة بس فشلت تقرأ شكل الرد
                log.info("الملف انرسل (تجاهلت خطأ قراءة الرد): %s", str(e)[:120])
                return True
            log.warning("فشل رفع الملف للدايركت: %s", e)
            if it.get("src") == "url" and it.get("url"):
                self.send_text(c.thread_id, M["upload_fail_link"].format(url=it["url"]))
                return True                      # انسلّم برابط مباشر، فلا نرجّع النقاط
            self.send_text(c.thread_id, M["upload_fail"])
            return False

    def deliver(self, c, items):
        tag = self._ref("dl", c)
        billed = self.bill_items(c, items, tag)
        if billed is None:
            return 0
        refs, story_cost, paid = billed
        sent, failed = 0, []
        TMP_DIR.mkdir(exist_ok=True, parents=True)
        tmp = Path(tempfile.mkdtemp(dir=str(TMP_DIR)))
        try:
            self.send_text(c.thread_id, M["downloading"])
            for i, it in enumerate(items):
                try:
                    path = self.fetch_item(it, tmp, i)
                except Exception as e:
                    log.warning("فشل التحميل: %s", e)
                    self.send_text(c.thread_id, explain_error(e))
                    failed.append(i)
                    continue
                if self.send_media(c, path, it):
                    sent += 1
                else:
                    failed.append(i)
                if i + 1 < len(items):
                    time.sleep(random.uniform(0.5, 1.0))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        refunded = 0
        if self.eco and failed and any(refs):
            if story_cost:
                refunded = self.eco.refund(c.uid, refs[0], amount=story_cost * len(failed) // len(items))
            else:
                refunded = sum(self.eco.refund(c.uid, refs[i]) for i in failed if refs[i])
        self.receipt(c, paid - refunded)
        return sent

    # ── الاختيارات
    def on_choice(self, c, n, pend, count=None):
        if not pend:
            return self.send_text(c.thread_id, M["no_pending"])
        kind, d = pend["kind"], pend["data"]
        bad = lambda: self.send_text(c.thread_id, M["bad_choice"])  # noqa: E731
        if kind == "quality":
            if not 1 <= n <= len(d["options"]):
                return bad()
            self.pending.pop(c.uid, None)
            return self.deliver(c, [d["options"][n - 1]])
        if kind == "pick":
            items = d["items"]
            if n == 0:
                chosen = items[: int(self.cfg["story_max"])]
            elif 1 <= n <= len(items):
                chosen = [items[n - 1]]
            else:
                return bad()
            self.pending.pop(c.uid, None)
            sent = self.deliver(c, chosen)
            if len(chosen) > 1:
                self.send_text(c.thread_id, M["done_n"].format(n=sent, total=len(chosen)))
            return
        if kind == "platform":
            if n not in (1, 2, 3):
                return bad()
            self.pending.pop(c.uid, None)
            fn = {1: self.show_tt_profile, 2: self.show_ig_profile, 3: self.start_stories}[n]
            return fn(c, d["username"])
        if kind == "after_ig":
            if n not in (1, 2, 3, 4):
                return bad()
            pend["exp"] = time.time() + self.ttl
            if n in (2, 3):                       # 3 = رقم القائمة القديمة (قبل ما انشالت قوائم المتابعين الفردية)
                return self.start_stories(c, d["username"])
            return self.ig_unfollowers(c, d, count)   # 1 والقديم 4؛ «1 200» القديمة ما زالت تشتغل
        return self.send_text(c.thread_id, M["no_pending"])

    # ── ستوريات
    def ig_user(self, username):
        try:
            js = self.api(f"users/{username.lower()}/usernameinfo/")
        except Exception as e:
            if is_not_found(e):
                return None, "notfound"
            raise
        u = (js or {}).get("user")
        return (u, "ok") if u else (None, "notfound")

    def ig_status_text(self, username):
        try:
            st = username_state(self.cl, username)
        except Exception:
            st = None
        return ig_status_message(username, st)

    def fetch_stories(self, pk):
        params = None
        try:
            from instagrapi import config as igcfg
            caps = getattr(igcfg, "SUPPORTED_CAPABILITIES", None)
            if caps:
                params = {"supported_capabilities_new": json.dumps(caps)}
        except Exception:
            params = None
        reel = (self.api(f"feed/user/{pk}/story/", params) or {}).get("reel") or {}
        out = []
        for it in reel.get("items") or []:
            s = norm_story(it)
            if s and s.get("url"):
                out.append(s)
        return out

    def start_stories(self, c, username, story_id=None):
        self.send_text(c.thread_id, M["working"])
        try:
            user, _ = self.ig_user(username)
            if not user:
                return self.send_text(c.thread_id, self.ig_status_text(username))
            if user.get("is_private"):
                # حتى لو حساب البوت يتابعه: ما نعرض محتوى الحسابات الخاصة لأحد
                return self.send_text(c.thread_id,
                                      M["no_stories_private"].format(user=user.get("username") or username))
            stories = self.fetch_stories(user.get("pk") or user.get("pk_id"))
        except Exception as e:
            log.warning("ستوريات فشلت: %s", e)
            return self.send_text(c.thread_id, explain_error(e))
        uname = user.get("username") or username
        if story_id:
            sel = [s for s in stories if s["pk"] == str(story_id)]
            if sel:
                stories = sel
        if not stories:
            msg = M["no_stories_private"] if user.get("is_private") else M["no_stories"]
            return self.send_text(c.thread_id, msg.format(user=uname))
        items = stories[:20]
        for i, s in enumerate(items, 1):
            if s["kind"] == "video":
                kind = "فيديو" + (f" {fmt_dur(s['duration'])}" if s.get("duration") else "")
            else:
                kind = "صورة"
            s["label"] = f"{kind} — {ago(s['taken_at'])}"
            s["story"] = True
        self.present_plan(c, {"mode": "pick", "title": f"ستوريات @{uname}", "items": items})

    # ── معلومات تيك توك
    def show_tt_profile(self, c, username):
        if not self.can_pay(c, "tt_info"):
            return
        self.send_text(c.thread_id, M["working"])
        try:
            res = tt_fetch_profile(username)
        except Exception as e:
            log.warning("تيك توك فشل: %s", e)
            return self.send_text(c.thread_id, explain_error(e))
        self.send_text(c.thread_id, tt_render(res, self.brand))
        if res["status"] == "ok":
            if self.eco:
                ok, cost, _ = self.eco.charge(c.uid, "tt_info", ref=self._ref("tt", c))
                self.receipt(c, cost)

    # ── معلومات انستا
    def show_ig_profile(self, c, username):
        if not self.can_pay(c, "ig_info"):
            return
        self.send_text(c.thread_id, M["working"])
        try:
            user, _ = self.ig_user(username)
        except Exception as e:
            log.warning("معلومات انستا فشلت: %s", e)
            return self.send_text(c.thread_id, explain_error(e))
        if not user:
            return self.send_text(c.thread_id, self.ig_status_text(username))
        def build():
            import cards
            pic = ((user.get("hd_profile_pic_url_info") or {}).get("url") or user.get("profile_pic_url") or "")
            return cards.profile_card(user, self.brand, cards.fetch_images([pic]).get(pic))
        self.send_card(c.thread_id, build)               # صورة البطاقة + النص التفصيلي (مو بدل بعض)
        self.send_text(c.thread_id, ig_render(user, self.brand))
        if self.eco:
            ok, cost, _ = self.eco.charge(c.uid, "ig_info", ref=self._ref("ig", c))
            self.receipt(c, cost)
        self.pending[c.uid] = {"kind": "after_ig",
                               "data": {"username": user.get("username") or username,
                                        "pk": str(user.get("pk") or user.get("pk_id")),
                                        "private": bool(user.get("is_private")),
                                        "followers": user.get("follower_count"),
                                        "following": user.get("following_count")},
                               "exp": time.time() + self.ttl}
        self.send_text(c.thread_id, M["after_ig_menu"])

    def _list_count(self, count):
        """العدد المطلوب: اللي حدده المستخدم، وإلا الافتراضي (كبير). دايماً ضمن السقف."""
        default = int(self.cfg.get("list_default") or 150)
        top = int(self.cfg.get("list_max") or 600)
        return max(1, min(int(count) if count else default, top))

    def ig_unfollowers(self, c, d, count=None):
        """حسابات يتابعها الحساب وهي ما تتابعه. لو انستا ما رجّع قائمة المتابعين كاملة، كل اسم ينفحص لحاله
        (follows_account) وما ينعرض إلا المؤكّد — حتى ما يطلع أحد يتابعه فعلاً."""
        if d.get("private"):
            return self.send_text(c.thread_id, M["list_private"])
        if not self.can_pay(c, "list"):
            return
        self.send_text(c.thread_id, M["working"])
        scan = int(self.cfg.get("list_scan_max") or 3000)
        try:
            fing, fing_done = self.fetch_follow_ex(d["pk"], "following", scan)
            fers, fers_done = self.fetch_follow_ex(d["pk"], "followers", scan)
            res = follow_gap(fing, fers, fing_done, fers_done, d.get("following"), d.get("followers"),
                             verify=lambda u: self.follows_account(d["pk"], u["pk"], u["username"]),
                             verify_max=int(self.cfg.get("verify_max") or 120),
                             verify_seconds=float(self.cfg.get("verify_seconds") or 45),
                             on_verify=lambda n: self.send_text(c.thread_id, M["gap_verifying"].format(n=n)))
        except Exception as e:
            log.warning("قوائم انستا فشلت: %s", e)
            return self.send_text(c.thread_id, M["list_private"] if is_private_err(e) else explain_error(e))
        if not fing:
            return self.send_text(c.thread_id, M["list_private"] if d.get("private") else M["list_empty"])
        rows_all = [{"pk": u["pk"], "username": u["username"], "name": u["full_name"], "private": u.get("is_private")}
                    for u in res["rows"]]
        notes = "\n".join(gap_notes(res))
        if not rows_all:
            if res["mode"] in ("partial", "unchecked"):
                self.send_text(c.thread_id, "ℹ️ ما طلع عندي حساب مؤكد.\n" + notes)
            else:
                self.send_text(c.thread_id, M["gap_all_back"].format(who=d["username"]) + (
                    "\n" + notes if res["mode"] == "verified" else ""))
        else:
            want = self._list_count(count)
            rows = rows_all[:want]
            more = ""
            if len(rows) < len(rows_all):
                more = f"\nللمزيد: اكتب {ltr('1 ' + str(min(want * 2, int(self.cfg.get('list_max') or 600))))}"
            links = len(rows) <= int(self.cfg.get("list_links_max") or 10)
            self.send_text(c.thread_id, render_list("🚫 حسابات {who} يتابعها وهي ما تتابعه", rows, who=d["username"],
                                                    links=links, total=len(rows_all), note=more, intro=notes),
                           limit=900)
        if self.eco:
            ok, cost, _ = self.eco.charge(c.uid, "list", ref=self._ref("ls", c))
            self.receipt(c, cost)


# ───────────────────────── تشغيل ─────────────────────────
def setup_logging():
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root = logging.getLogger("igbot")
    root.setLevel(logging.INFO)
    if not root.handlers:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
        try:
            fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except Exception:
            pass
    logging.getLogger("instagrapi").setLevel(logging.WARNING)


def ensure_moviepy_shim():
    """instagrapi يحتاج moviepy يحلل الفيديو قبل رفعه بالدايركت. إذا مو مثبت (أو نسخته الجديدة ما فيها
    moviepy.editor) نركّب بديل خفيف فوق ffmpeg/ffprobe. يرجّع 'moviepy' أو 'shim' أو None."""
    try:
        import moviepy.editor  # noqa: F401
        return "moviepy"
    except Exception:
        pass
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return None
    import subprocess
    import types

    class VideoFileClip:
        def __init__(self, filename, *args, **kwargs):
            self.filename = str(filename)
            r = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height:format=duration", "-of", "json", self.filename],
                capture_output=True, text=True, timeout=60)
            js = json.loads(r.stdout or "{}")
            st = (js.get("streams") or [{}])[0]
            self.w, self.h = to_int(st.get("width")), to_int(st.get("height"))
            self.size = [self.w, self.h]
            try:
                self.duration = float((js.get("format") or {}).get("duration") or 0)
            except ValueError:
                self.duration = 0.0

        def save_frame(self, filename, t=0, *args, **kwargs):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{float(t):.3f}", "-i", self.filename,
                            "-frames:v", "1", str(filename)], check=True, timeout=60)

        def close(self):
            pass

    editor = types.ModuleType("moviepy.editor")
    editor.VideoFileClip = VideoFileClip
    pkg = sys.modules.get("moviepy")
    if pkg is None:
        pkg = types.ModuleType("moviepy")
        pkg.__path__ = []
        sys.modules["moviepy"] = pkg
    pkg.editor = editor
    sys.modules["moviepy.editor"] = editor
    return "shim"


def parse_delay(v, default=(0.1, 0.4)):
    """[أقل, أكثر] ثواني (أو رقم وحيد). 0/فاضي = بدون تأخير. قيمة خربانة = الافتراضي."""
    if v in (None, "", False, 0, 0.0):
        return None
    try:
        lo, hi = (float(v), float(v)) if isinstance(v, (int, float, str)) else (float(v[0]), float(v[1]))
    except (TypeError, ValueError, IndexError):
        lo, hi = default
    lo, hi = min(lo, hi), max(lo, hi)
    return [lo, hi] if hi > 0 else None


def _login_state_path():
    return SETTINGS_PATH.parent / "login_fail.json"


def _login_cooldown(role):
    """بعد فشل دخول (خصوصاً 429) نمنع حلقة إعادة التشغيل من ضرب انستا كل ثواني: ننتظر المتبقي من فترة الراحة."""
    try:
        st = json.loads(_login_state_path().read_text(encoding="utf-8"))
        left = float(st.get("until", 0)) - time.time()
    except Exception:
        return
    if left > 0 and role == "main":
        log.warning("⏳ آخر دخول فشل (%s) — أنتظر %d ثانية قبل المحاولة حتى ما يطول الحظر", st.get("why", "?"), left)
        time.sleep(min(left, 3600))


def _login_failed(role, err):
    if role != "main":
        return
    try:
        p = _login_state_path()
        try:
            n = int(json.loads(p.read_text(encoding="utf-8")).get("n", 0)) + 1
        except Exception:
            n = 1
        is429 = "429" in err or "too many" in err.lower() or "wrong" in err.lower()
        wait = min((900 if is429 else 120) * (2 ** min(n - 1, 2)), 3600)
        p.write_text(json.dumps({"n": n, "until": time.time() + wait, "why": "429" if is429 else "login"}), encoding="utf-8")
        log.error("🛑 فشل الدخول (مرة %d). راحة %d ثانية قبل المحاولة الجاية — إذا استمر 429 غيّر السيشن ايدي (سيشن جديد من متصفح/شبكة ثانية).", n, wait)
    except Exception:
        pass


def _login_ok(role):
    try:
        _login_state_path().unlink()
    except OSError:
        pass


def make_client(cfg, role="main"):
    ensure_moviepy_shim()
    try:
        from instagrapi import Client
    except Exception as e:
        print("❌ مكتبة instagrapi مو مثبتة:", e)
        print("شغّل:  bash setup.sh")
        sys.exit(1)
    cl = Client()
    try:
        cl.delay_range = parse_delay(cfg.get("media_delay" if role == "media" else "ig_delay"),
                                     (0.5, 1.5) if role == "media" else (0.1, 0.4))
        log.info("⚙️ تأخير طلبات انستا (%s): %s | request_timeout=%s", role, cl.delay_range or "بدون",
                 getattr(cl, "request_timeout", "?"))
    except Exception:
        pass
    if SETTINGS_PATH.exists():
        try:
            cl.set_settings(cl.load_settings(SETTINGS_PATH))
        except Exception as e:
            log.warning("تعذر تحميل الإعدادات المحفوظة: %s", e)
    ok, last_err = False, ""
    _login_cooldown(role)
    if cfg.get("sessionid"):
        try:
            ok = bool(cl.login_by_sessionid(cfg["sessionid"]))
        except Exception as e:
            last_err = str(e)
            log.error("الدخول بالسيشن فشل: %s", e)
    if not ok and cfg.get("username") and cfg.get("password"):
        try:
            ok = bool(cl.login(cfg["username"], cfg["password"]))
        except Exception as e:
            last_err = str(e)
            log.error("الدخول بالباسورد فشل: %s", e)
    if not ok:
        print("❌ ما قدرت أدخل. جرب سيشن ايدي جديد، أو حط username و password بـ config.json (دخول مرة وحدة).")
        _login_failed(role, last_err)
        sys.exit(1)
    _login_ok(role)
    try:
        cl.dump_settings(SETTINGS_PATH)
    except Exception:
        pass
    return cl


def check():
    print("— فحص البيئة —")
    print("Python", sys.version.split()[0], "| platform:", sys.platform)
    try:
        import instagrapi
        print("✅ instagrapi", getattr(instagrapi, "__version__", ""))
    except Exception as e:
        print("❌ instagrapi:", e)
    try:
        import yt_dlp
        print("✅ yt-dlp", yt_dlp.version.__version__)
    except Exception as e:
        print("❌ yt-dlp (مطلوب لتيك توك):", e)
    print("✅ ffmpeg" if shutil.which("ffmpeg") else "⚠️ ffmpeg غير موجود (نفّذ: pkg install ffmpeg)")
    mv = ensure_moviepy_shim()
    print({"moviepy": "✅ moviepy مثبت",
           "shim": "✅ رفع الفيديو بالدايركت يشتغل عبر ffmpeg (بديل moviepy)"}.get(
        mv, "⚠️ ما فيه moviepy ولا ffmpeg — رفع الفيديو بالدايركت ما راح يشتغل"))
    cfg = load_config(interactive=False)
    if not (cfg["sessionid"] or (cfg["username"] and cfg["password"])):
        print("❌ ما فيه sessionid بـ config.json — شغّل python bot.py مرة وحدة وسيحفظه")
        return
    cl = make_client(cfg)
    bot = Bot(cl, cfg)
    try:
        bot.startup()
        print("✅ الدخول والإنبوكس شغالين")
    except SystemExit as e:
        print(e)
        return
    except Exception as e:
        print("❌ فشل:", e)
        return
    try:
        res = tt_fetch_profile("tiktok")
        print("✅ جلب بيانات تيك توك شغال" if res["status"] == "ok" else f"⚠️ تيك توك رجّع {res['status']}")
    except Exception as e:
        print("⚠️ تيك توك:", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="فحص سريع للبيئة والدخول")
    args = ap.parse_args()
    setup_logging()
    TMP_DIR.mkdir(exist_ok=True)
    if args.check:
        return check()
    cfg = load_config()
    cl = make_client(cfg)
    bot = Bot(cl, cfg)
    try:
        bot.startup()
    except SystemExit:
        raise
    except Exception as e:
        if is_login_required(e):
            sys.exit("❌ السيشن ايدي ما انقبل أو انتهى. جيب واحد جديد (أو حط username/password بـ config.json).")
        sys.exit(f"❌ فشل بدء البوت: {e}")
    log.info("🚀 البوت شغال... (Ctrl+C للإيقاف)")
    try:
        bot.run()
    except KeyboardInterrupt:
        log.info("تم الإيقاف")


if __name__ == "__main__":
    main()
