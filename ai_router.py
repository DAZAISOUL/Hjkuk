# -*- coding: utf-8 -*-
"""
ai_router.py — بوابة نماذج الذكاء (Gemini + أي مزوّد متوافق مع OpenAI).

المصادر (تندمج):
  1) ملف مفاتيح: سطر لكل مفتاح   provider | key | model | base_url(اختياري) | tier(strong/fast)
  2) متغير بيئة AI_KEYS (نفس الصيغة، الأسطر مفصولة بسطر جديد أو ;;)
  3) GEMINI_API_KEY (+ GEMINI_MODEL)  و  OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL

الاستخدام:
    ai = AIRouter(keys_path="ai_keys.txt", env=os.environ)
    ai.ask("سؤال", system="...", history=[{"role":"user","content":"..."}], tier="strong")

لا يرمي أخطاء أبداً: يرجّع None عند فشل كل المزوّدين، و last_error() يعطي سبب الفشل (منظَّف من المفاتيح).
مفتاح Gemini يُرسل بالهيدر x-goog-api-key وليس بالرابط حتى ما يتسرب للّوغ.
"""
import base64
import random
import logging
import os
import re
import time

log = logging.getLogger("igbot.ai")

DEFAULT_IMAGE_MODELS = ("gemini-2.5-flash-image", "gemini-3.1-flash-image-preview")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_STRONG = "gemini-3-flash-preview"
DEFAULT_GEMINI_FAST = "gemini-3.1-flash-lite"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"

# ───────────────────────── تنضيف ─────────────────────────
_CODE_FENCE = re.compile(r"```.*?```", re.S)
_MD_BOLD = re.compile(r"\*\*(.+?)\*\*")
_MD_UNDER = re.compile(r"__(.+?)__")
_MD_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_BOT_PREFIX = re.compile(r"^(ايجة|ايجه|إيجة|إيجه|Ayja|أوليفر|اوليفر|Oliver)\s*[:،\-]\s*", re.I)


_ANSWER_MARK = re.compile(
    r"(?im)^[ \t>*#\-]*(?:draft(?:\s*\d+)?|final(?:\s+(?:answer|reply|response|version|output))?|"
    r"output|response|reply|answer)[ \t*]*[:：][ \t*]*")
_META_LINE = re.compile(
    r"(?i)^[ \t>*#\-\d.)]*(?:wait|hmm+|okay|ok[,.]|let me|let's|lets|the user|user (?:said|asked|wants)|"
    r"i (?:should|need|will|must|can|think)|actually|note:|thinking|constraints?|check(?:ing)?|"
    r"option\s*\d|oliver (?:should|is|needs)|keep it|make it|too long|shorter|persona|draft|so,|but |now,)")
_LATIN = re.compile(r"[A-Za-z]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")


def strip_reasoning(text):
    """يشيل تفكير النموذج المسرّب (Wait… / Draft: …) ويبقي الرد النهائي فقط."""
    t = str(text or "")
    marks = list(_ANSWER_MARK.finditer(t))
    if marks and _LATIN.search(t[:marks[-1].start()]):
        t = t[marks[-1].end():]
    lines = t.splitlines()
    kept = []
    for ln in lines:
        lat, ar = len(_LATIN.findall(ln)), len(_ARABIC.findall(ln))
        if lat >= 6 and lat > ar and _META_LINE.match(ln):
            continue
        kept.append(ln)
    return "\n".join(kept).strip()


def trim_cut_sentence(text):
    """إذا انقطع الرد بنص التوكنز: يقصّه عند آخر نهاية جملة بدل ما يطلع نص مبتور."""
    cut = max(text.rfind(c) for c in ".!?؟!…\n")
    return text[:cut + 1].strip() if cut >= len(text) * 0.4 else text


# جمل «عرض المساعدة» اللي تنحط بآخر الرد (محتاج شي؟ أساعدك؟…): ما نريدها
_OFFER = re.compile(
    r"(محتاج|تحتاج|تحتاجين|تريد|تبي|تبغي|تبغى)\s*(مني\s*)?(شي|شيء|شئ|أي\s*شي|اي\s*شي|مساعد|خدم)|"
    r"(أ|ا)?(ك?د(ر|رت)|أقدر|اقدر|ممكن|تكدر\s*(اخليني|خليني)?|خلني|خليني)\s*(أ|ا)ساعد|"
    r"(أ|ا)ساعدك|(أ|ا)خدمك|شي\s*(أ|ا)سويلك|شنو\s*(أ|ا)سوي\s*لك|how can i help|need anything|anything i can help",
    re.I)
_SENT = re.compile(r"[^.!؟?\n…]+[.!؟?…]*|\n")


def strip_help_offers(text):
    """يحذف جمل عرض المساعدة اللي بآخر الرد (مثل: «محتاج شي معين أو أساعدك بشي؟»)، ويترك الباقي.
    ما يحذف لو هي كل الرد (يعني المستخدم سأل عنها فعلاً)."""
    parts = [p for p in _SENT.findall(text) if p.strip()]
    kept = list(parts)
    while len(kept) > 1 and _OFFER.search(kept[-1]):
        kept.pop()
    out = "".join(kept).strip()
    return out if out else text


QUESTION_KEEP = 0.15      # نسبة الردود اللي يُسمح تنتهي بسؤال (الباقي ننحذف سؤال الختام)


def _merge_sentences(text):
    """جمل مع إلصاق الايموجي/الفراغات بالجملة اللي قبلها."""
    out = []
    for p in _SENT.findall(text):
        if not p:
            continue
        if out and not re.search(r"\w", p):
            out[-1] += p
        elif p.strip():
            out.append(p)
    return out


def limit_questions(text, keep=QUESTION_KEEP, rnd=random.random):
    """يمنع «أسلوب المقابلة» (كل رد ينتهي بـ«شنو رايك؟/شلونك؟»):
    أسئلة الختام تنحذف بنسبة 1-keep إذا قبلها جملة غير سؤال، وما يصير أكثر من سؤال واحد بالختام.
    رد كله أسئلة يبقى أول سؤال بس. رد من جملة وحدة ما نلمسه."""
    try:
        parts = _merge_sentences(text)
        if len(parts) < 2:
            return text
        isq = [bool(re.search(r"[؟?][^\w]*$", p.strip())) for p in parts]
        if not any(isq):
            return text
        if all(isq):
            return parts[0].strip()
        n = len(parts)
        i = n
        while i > 0 and isq[i - 1]:
            i -= 1                                   # بداية كتلة أسئلة الختام
        if i == n:
            return text                              # ما ينتهي بسؤال
        end = i + 1 if rnd() < keep else i           # نادراً نخلي أول سؤال بالكتلة
        return "".join(parts[:end]).strip() or text
    except Exception:
        return text


def clean_reply(text):
    """يشيل ماركداون/نجوم وبادئة اسم البوت وتفكير النموذج المسرّب."""
    if not text:
        return ""
    t = strip_reasoning(str(text)).strip()
    t = _CODE_FENCE.sub(lambda m: m.group(0).strip("`"), t)
    t = _MD_BOLD.sub(r"\1", t)
    t = _MD_UNDER.sub(r"\1", t)
    t = _MD_ITALIC.sub(r"\1", t)
    t = t.strip("\"'“” \n")
    t = _BOT_PREFIX.sub("", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return strip_help_offers(t.strip()).strip()


_SECRET_PATTERNS = [
    re.compile(r"(?i)([?&](?:key|api_key|apikey|access_token|token)=)[^&\s'\"]+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\bgsk_[0-9A-Za-z]{16,}"),
    re.compile(r"\bsk-[0-9A-Za-z_\-]{16,}"),
]


def scrub(text, extra=()):
    """يخفي أي مفتاح/توكن من نص خطأ أو رابط."""
    s = str(text or "")
    for k in extra:
        if k and len(k) >= 6:
            s = s.replace(k, "***")
    s = _SECRET_PATTERNS[0].sub(r"\1***", s)
    s = _SECRET_PATTERNS[1].sub(r"\1***", s)
    for rx in _SECRET_PATTERNS[2:]:
        s = rx.sub("***", s)
    return s


def _thinking_config(model, level=None):
    """أقل تفكير ممكن حسب جيل النموذج (null = ما نرسل شي). level="low" للأسئلة المعقدة."""
    m = (model or "").lower()
    low = level == "low"
    if m.startswith("gemini-3"):
        return {"thinkingLevel": "low" if low else "minimal"}
    if "2.5-flash" in m or "2.5-flash-lite" in m:
        return {"thinkingBudget": 512 if low else 0}
    return None


class _Provider:
    __slots__ = ("provider", "key", "model", "base_url", "tier")

    def __init__(self, provider, key, model, base_url, tier):
        self.provider, self.key, self.model, self.base_url, self.tier = provider, key, model, base_url, tier


def _make_provider(provider, key, model=None, base_url=None, tier=None):
    provider = (provider or "").strip().lower()
    key = (key or "").strip()
    tier = (tier or "strong").strip().lower() or "strong"
    if not provider or not key:
        return None
    model = (model or "").strip() or None
    base_url = (base_url or "").strip() or None
    if provider == "gemini":
        model = model or (DEFAULT_GEMINI_FAST if tier == "fast" else DEFAULT_GEMINI_STRONG)
        base_url = None
    else:
        model = model or DEFAULT_OPENAI_MODEL
        base_url = base_url or DEFAULT_OPENAI_BASE
    return _Provider(provider, key, model, base_url, tier)


def parse_keys_text(text):
    out = []
    for raw in (text or "").replace(";;", "\n").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        parts += [""] * (5 - len(parts))
        p = _make_provider(parts[0], parts[1], parts[2], parts[3], parts[4])
        if p:
            out.append(p)
    return out


class _RequestsHttp:
    """Session واحدة = اتصال TLS ينعاد استعماله (يوفّر ~0.2-0.5 ثانية لكل طلب)."""

    def __init__(self):
        import requests
        self.s = requests.Session()
        from requests.adapters import HTTPAdapter
        self.s.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=16))

    def post(self, url, headers=None, json=None, timeout=25):
        return self.s.post(url, headers=headers, json=json, timeout=timeout)


class AIRouter:
    def __init__(self, keys_text=None, keys_path=None, env=None, clock=time.time, http=None):
        self.clock = clock
        self.rng = random.Random()
        self.http = http
        self._cool = {}
        self._fails = {}
        self._icool = {}
        self._no_think = set()     # مزوّدين رفضوا إعداد التفكير → نبعث لهم بدونه
        self._last_error = ""
        self.providers = []
        env = dict(env if env is not None else {})
        if keys_path and os.path.exists(keys_path):
            try:
                with open(keys_path, encoding="utf-8") as f:
                    self.providers += parse_keys_text(f.read())
            except OSError as e:
                log.warning("تعذر قراءة ملف المفاتيح: %s", e.__class__.__name__)
        if keys_text:
            self.providers += parse_keys_text(keys_text)
        if env.get("AI_KEYS"):
            self.providers += parse_keys_text(env["AI_KEYS"])
        if env.get("GEMINI_API_KEY"):
            p = _make_provider("gemini", env["GEMINI_API_KEY"], env.get("GEMINI_MODEL"), None, "strong")
            if p:
                self.providers.append(p)
        if env.get("OPENAI_API_KEY"):
            p = _make_provider("openai", env["OPENAI_API_KEY"], env.get("OPENAI_MODEL"),
                               env.get("OPENAI_BASE_URL"), "strong")
            if p:
                self.providers.append(p)
        # إزالة التكرار (نفس المزوّد+المفتاح+الموديل)
        seen, uniq = set(), []
        for p in self.providers:
            sig = (p.provider, p.key, p.model, p.base_url)
            if sig not in seen:
                seen.add(sig)
                uniq.append(p)
        self.providers = uniq

    # ── حالة
    def available(self):
        return bool(self.providers)

    def last_error(self):
        return self._last_error

    def _keys(self):
        return [p.key for p in self.providers]

    # ── كولداون لكل مفتاح
    def _ok(self, p):
        return self.clock() >= self._cool.get(id(p), 0)

    def _mark_fail(self, p, status=None):
        n = self._fails.get(id(p), 0) + 1
        self._fails[id(p)] = n
        base = 60 if status == 429 else 10
        self._cool[id(p)] = self.clock() + min(300, base * n)

    def _mark_ok(self, p):
        self._fails[id(p)] = 0
        self._cool.pop(id(p), None)

    def _ordered(self, tier):
        want = "fast" if tier in ("gemma", "fast", "cheap") else "strong"
        ready = [p for p in self.providers if self._ok(p)]
        cooling = [p for p in self.providers if not self._ok(p)]
        return ([p for p in ready if p.tier == want] + [p for p in ready if p.tier != want] + cooling)

    # ── الاستدعاءات
    def _gemini(self, p, prompt, system, history, max_tokens, temperature, timeout, model=None, images=None,
                search=False, think=None):
        model = model or p.model
        contents = []
        for m in history or []:
            role = "model" if m.get("role") in ("assistant", "model") else "user"
            contents.append({"role": role, "parts": [{"text": str(m.get("content", ""))}]})
        parts = [{"inline_data": {"mime_type": mt, "data": base64.b64encode(raw).decode()}}
                 for mt, raw in (images or [])]
        parts.append({"text": prompt})
        contents.append({"role": "user", "parts": parts})
        # +256 احتياط لو النموذج فكّر؛ مع تفكير low نزيد لأن توكنز التفكير تُحسب من نفس الحد
        gen = {"maxOutputTokens": max_tokens + (1024 if think == "low" else 256), "temperature": temperature}
        think = None if (id(p), model) in self._no_think else _thinking_config(model, think)
        if think:
            gen["thinkingConfig"] = think        # بدون تفكير طويل: أسرع بكثير وما ياكل توكنز الرد
        body = {"contents": contents, "generationConfig": gen}
        if search:
            body["tools"] = [{"google_search": {}}]      # بحث ويب (grounding) للحقائق الحالية
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        hdr = {"x-goog-api-key": p.key, "Content-Type": "application/json"}
        r = self.http.post(GEMINI_URL.format(model=model), headers=hdr, json=body, timeout=timeout)
        if think and getattr(r, "status_code", 200) == 400:   # النموذج ما يدعم هالإعداد → نعيد بدونه ونتذكر
            self._no_think.add((id(p), model))
            gen.pop("thinkingConfig", None)
            r = self.http.post(GEMINI_URL.format(model=model), headers=hdr, json=body, timeout=timeout)
        return r, self._gemini_text

    @staticmethod
    def _gemini_text(data):
        cand = (data.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(x.get("text", "") for x in parts if not x.get("thought")).strip()
        if cand.get("finishReason") == "MAX_TOKENS" and text:
            text = trim_cut_sentence(text)
        return text

    def _openai(self, p, prompt, system, history, max_tokens, temperature, timeout, model=None, images=None,
                search=False, think=None):
        msgs = ([{"role": "system", "content": system}] if system else [])
        for m in history or []:
            role = "assistant" if m.get("role") in ("assistant", "model") else "user"
            msgs.append({"role": role, "content": str(m.get("content", ""))})
        if images:
            content = [{"type": "text", "text": prompt}] + [
                {"type": "image_url", "image_url": {"url": f"data:{mt};base64,{base64.b64encode(raw).decode()}"}}
                for mt, raw in images]
        else:
            content = prompt
        msgs.append({"role": "user", "content": content})
        body = {"model": model or p.model, "messages": msgs, "max_tokens": max_tokens, "temperature": temperature}
        r = self.http.post(p.base_url.rstrip("/") + "/chat/completions",
                           headers={"Authorization": f"Bearer {p.key}"}, json=body, timeout=timeout)
        return r, self._openai_text

    @staticmethod
    def _openai_text(data):
        return (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()

    def ask(self, prompt, system=None, history=None, tier=None, max_tokens=400,
            temperature=0.8, timeout=9, images=None, humanize=True, search=False, think=None):
        """يرجّع نص الرد أو None. لا يرمي أبداً."""
        try:
            if not self.providers:
                self._last_error = "no providers configured"
                return None
            if self.http is None:
                self.http = _RequestsHttp()
            last = ""
            for p in self._ordered(tier):
                status = None
                try:
                    fn = self._gemini if p.provider == "gemini" else self._openai
                    # tier سريع + مفتاح Gemini بموديل القوي الافتراضي → نجرّب الموديل السريع (أسرع بكثير)،
                    # وإذا انرفض (موديل غير موجود/غير مدعوم) نرجع للموديل الأصلي بنفس الطلب.
                    fast = (tier in ("gemma", "fast", "cheap") and p.provider == "gemini"
                            and p.model == DEFAULT_GEMINI_STRONG and p.tier != "fast")
                    kw = {"images": images} if images else {}
                    if think and p.provider == "gemini":
                        kw["think"] = think
                    use_search = bool(search) and p.provider == "gemini"
                    fmodel = DEFAULT_GEMINI_FAST if fast else None
                    # محاولات: (بحث + موديل سريع) ← بدون بحث ← الموديل الأصلي. 400/404 = غير مدعوم فننزل درجة.
                    variants = [(fmodel, use_search)]
                    if use_search:
                        variants.append((fmodel, False))
                    if fast:
                        variants.append((None, False))
                    for vmodel, vsearch in variants:
                        kw2 = dict(kw)
                        if vsearch:
                            kw2["search"] = True
                        r, extract = fn(p, prompt, system, history, max_tokens, temperature, timeout,
                                        model=vmodel, **kw2)
                        status = getattr(r, "status_code", 200)
                        if status not in (400, 404):
                            break
                    if status != 200:
                        last = f"{p.provider}: HTTP {status}"
                        self._mark_fail(p, status)
                        continue
                    out = clean_reply(extract(r.json()))
                    if out and humanize:
                        out = limit_questions(out, rnd=self.rng.random)
                    if out:
                        self._mark_ok(p)
                        self._last_error = ""
                        return out
                    last = f"{p.provider}: empty reply"
                    self._mark_fail(p)
                except Exception as e:
                    last = scrub(f"{p.provider}: {e.__class__.__name__}: {e}", self._keys())
                    self._mark_fail(p, status)
            self._last_error = scrub(last or "all providers failed", self._keys())
            log.warning("AI failed: %s", self._last_error)
            return None
        except Exception as e:  # حماية أخيرة
            self._last_error = scrub(f"{e.__class__.__name__}: {e}", self._keys())
            return None

    # ── توليد الصور (Gemini فقط؛ يعتمد على أن المفتاح عنده حصة موديل صور)
    def image_available(self):
        return any(p.provider == "gemini" for p in self.providers)

    def generate_image(self, prompt, images=None, timeout=60):
        """يرجّع (bytes, mime) أو None. لا يرمي أبداً. كولداون الصور منفصل عن النص."""
        try:
            if self.http is None:
                self.http = _RequestsHttp()
            models = [m.strip() for m in (os.environ.get("GEMINI_IMAGE_MODEL") or "").split(",") if m.strip()] \
                or list(DEFAULT_IMAGE_MODELS)
            last = "no gemini keys"
            now = self.clock()
            for p in [q for q in self.providers if q.provider == "gemini"]:
                if now < self._icool.get(id(p), 0):
                    continue
                for model in models:
                    try:
                        parts = [{"inline_data": {"mime_type": mt, "data": base64.b64encode(raw).decode()}}
                                 for mt, raw in (images or [])]
                        parts.append({"text": prompt})
                        body = {"contents": [{"role": "user", "parts": parts}],
                                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}
                        r = self.http.post(GEMINI_URL.format(model=model),
                                           headers={"x-goog-api-key": p.key, "Content-Type": "application/json"},
                                           json=body, timeout=timeout)
                        st = getattr(r, "status_code", 200)
                        if st == 429:
                            self._icool[id(p)] = self.clock() + 300
                            last = "image: HTTP 429"
                            break                       # المفتاح مستنزف → المفتاح التالي
                        if st != 200:
                            last = f"image {model}: HTTP {st}"
                            continue                    # الموديل غير متاح لهالمفتاح → الموديل التالي
                        for cand in (r.json().get("candidates") or []):
                            for part in (cand.get("content") or {}).get("parts") or []:
                                d = part.get("inlineData") or part.get("inline_data")
                                if d and d.get("data"):
                                    return base64.b64decode(d["data"]), d.get("mimeType") or d.get("mime_type") or "image/png"
                        last = f"image {model}: no image in reply"
                    except Exception as e:
                        last = scrub(f"image: {e.__class__.__name__}: {e}", self._keys())
            self._last_error = scrub(last, self._keys())
            log.warning("image gen failed: %s", self._last_error)
            return None
        except Exception as e:
            self._last_error = scrub(f"{e.__class__.__name__}: {e}", self._keys())
            return None
