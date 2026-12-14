#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوت انستا الموحّد — تحميل + معلومات حسابات + نقاط + مجموعات ايجة (تصويت/ذكاء اصطناعي/إدارة)

التشغيل:      python igbot.py
فحص سريع:    python igbot.py --check
"""

import argparse
import logging
import os
import sqlite3
import sys
import threading
from pathlib import Path

import dm_core
from dm_core import BASE, DATA, DB_PATH, log, setup_logging


def _first_existing(*paths):
    for p in paths:
        if p and Path(p).exists():
            return str(p)
    return None


def open_db(path=None):
    db = sqlite3.connect(str(path or DB_PATH), check_same_thread=False)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    return db


def build(cl, cfg, db=None, env=None, workers=None, inline=False, heavy_workers=None, media_cl=None):
    """يركّب كل المكونات حول عميل انستا. يرجّع الـ Bot جاهز للتشغيل (استدعِ bot.startup() بعدها)."""
    from ai_router import AIRouter
    from botmemory import Memory
    from economy import Economy
    from group_service import GroupService
    from igcommon import InlineExecutor, KeyedExecutor, LockedClient, load_character
    from points_ui import PointsUI

    env = os.environ if env is None else env
    db = db or open_db()
    db_lock = threading.RLock()
    wrapped = cl if isinstance(cl, LockedClient) else LockedClient(cl)
    bot = dm_core.Bot(wrapped, cfg)
    executor = InlineExecutor() if inline else KeyedExecutor(workers or int(cfg.get("workers") or 8))
    heavy = InlineExecutor() if inline else KeyedExecutor(heavy_workers or int(cfg.get("heavy_workers") or 6))
    if media_cl is not None and not isinstance(media_cl, LockedClient):
        media_cl = LockedClient(media_cl)

    pts = dict(cfg.get("points") or {})
    eco = ui = None
    if pts.get("enabled", True):
        eco = Economy(db, db_lock, cfg=pts)
        ui = PointsUI(eco, brand=bot.brand)

    keys_path = _first_existing(DATA / "ai_keys.txt", BASE / "ai_keys.txt")
    ai = AIRouter(keys_path=keys_path, env=dict(env))
    persona_path = _first_existing(DATA / "persona.txt", BASE / "persona.txt")
    persona = ""
    if persona_path:
        try:
            persona = Path(persona_path).read_text("utf-8").strip()
        except OSError:
            pass

    character_path = _first_existing(DATA / "character.txt", BASE / "character.txt")
    character = load_character(character_path)
    memory = Memory(db, db_lock)
    groups = None
    gcfg = dict(cfg.get("groups") or {})
    if str(cfg.get("mode", "both")).lower() != "dm" and gcfg.get("enabled", True):
        gcfg.setdefault("persona_path", persona_path or "persona.txt")
        gcfg.setdefault("character_path", character_path or "character.txt")
        groups = GroupService(bot, gcfg, db, db_lock, ai=ai, memory=memory, eco=eco, points_ui=ui)
    bot.attach(eco=eco, ui=ui, groups=groups, ai=ai if ai.available() else None, executor=executor,
               persona=persona, heavy=heavy, media_cl=media_cl, character=character)
    return bot


def warn_storage():
    on_railway = bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID"))
    if on_railway and not (os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")):
        log.warning("⚠️ شغّال على Railway بدون Volume: النقاط والذاكرة تنمسح مع كل إعادة نشر! "
                    "أضف Volume (Mount path: /data) وحط متغير DATA_DIR=/data")
    log.info("📁 مجلد البيانات: %s", DATA)


def check():
    dm_core.check()
    try:
        db = open_db()
        db.execute("SELECT 1")
        print("✅ قاعدة البيانات شغالة:", DB_PATH)
    except Exception as e:
        print("❌ قاعدة البيانات:", e)
    from ai_router import AIRouter
    keys_path = _first_existing(DATA / "ai_keys.txt", BASE / "ai_keys.txt")
    ai = AIRouter(keys_path=keys_path, env=dict(os.environ))
    print("✅ الذكاء الاصطناعي: مفاتيح موجودة" if ai.available()
          else "ℹ️ الذكاء الاصطناعي غير مفعّل (ما فيه مفاتيح — اختياري)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="فحص سريع للبيئة والدخول")
    args = ap.parse_args()
    setup_logging()
    DATA.mkdir(parents=True, exist_ok=True)
    dm_core.TMP_DIR.mkdir(exist_ok=True, parents=True)
    if args.check:
        return check()
    warn_storage()
    cfg = dm_core.load_config(interactive=sys.stdin.isatty())
    if not (cfg["sessionid"] or (cfg.get("username") and cfg.get("password"))):
        sys.exit("❌ ما فيه سيشن ايدي. حطه بملف config.json أو بمتغير IG_SESSIONID.")
    cl = dm_core.make_client(cfg)
    media = None
    if cfg.get("media_client", True):
        try:
            media = dm_core.make_client(cfg, role="media")   # جلسة ثانية لرفع الملفات فقط
        except (SystemExit, Exception):
            media = None
            log.warning("ما انفتح عميل الرفع المستقل — الرفع يمر بنفس العميل (أبطأ)")
    bot = build(cl, cfg, media_cl=media)
    try:
        bot.startup()
    except SystemExit:
        raise
    except Exception as e:
        if dm_core.is_login_required(e):
            sys.exit("❌ السيشن ايدي ما انقبل أو انتهى. جيب واحد جديد.")
        sys.exit(f"❌ فشل بدء البوت: {e}")
    log.info("🚀 البوت شغال (الوضع: %s | النقاط: %s | الكروبات: %s) — Ctrl+C للإيقاف",
             cfg.get("mode", "both"), "تشغيل" if bot.eco else "إيقاف", "تشغيل" if bot.groups else "إيقاف")
    try:
        bot.run()
    except KeyboardInterrupt:
        log.info("تم الإيقاف")
    finally:
        for ex in {id(bot.executor): bot.executor, id(bot.heavy): bot.heavy}.values():
            try:
                ex.shutdown()
            except Exception:
                pass


if __name__ == "__main__":
    main()
