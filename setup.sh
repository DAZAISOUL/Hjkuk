#!/data/data/com.termux/files/usr/bin/bash
# تثبيت متطلبات بوت الدايركت على Termux — شغّله مرة وحدة:  bash setup.sh
set -u

TUR="https://termux-user-repository.github.io/pypi/"
PKGS="instagrapi yt-dlp requests"

step() { echo; echo "━━ $1"; }

step "[1/5] تثبيت أدوات النظام"
pkg update -y
pkg upgrade -y -o Dpkg::Options::="--force-confold"
pkg install -y python python-pillow ffmpeg clang libffi openssl || { echo "❌ فشل تثبيت حزم النظام"; exit 1; }

step "[2/5] تثبيت pydantic (نسخ جاهزة لأندرويد)"
pip install --extra-index-url "$TUR" "pydantic==2.12.5" "pydantic-core==2.41.5" \
  || echo "⚠️ ما نزلت النسخ الجاهزة — راح أجرب بالطريقة الثانية بعد شوي"

step "[3/5] تثبيت المكتبات: $PKGS"
if ! pip install --extra-index-url "$TUR" $PKGS; then
  step "[3b] الطريقة الثانية: بناء pydantic-core من المصدر (ياخذ 10-20 دقيقة)"
  pkg install -y rust binutils make || { echo "❌ فشل تثبيت rust"; exit 1; }
  export ANDROID_API_LEVEL="$(getprop ro.build.version.sdk 2>/dev/null || echo 24)"
  pip install $PKGS || { echo "❌ فشل التثبيت. جرب VPN (بعض المزودات تحجب المستودعات) وأعد: bash setup.sh"; exit 1; }
fi

step "[4/5] تحقق"
python - <<'PY' || { echo "❌ في مكتبة ناقصة، راجع الأخطاء فوق"; exit 1; }
import importlib
for m in ("instagrapi", "yt_dlp", "requests", "PIL"):
    importlib.import_module(m)
    print("✅", m)
PY

step "[5/5] خلصت 🎉"
echo "الخطوة الجاية:"
echo "  python igbot.py --check    # فحص سريع (اختياري)"
echo "  python igbot.py            # تشغيل البوت (أول مرة يطلب السيشن ايدي)"
echo "نصيحة: termux-wake-lock  عشان ما يوقف البوت لو طفيت الشاشة"
