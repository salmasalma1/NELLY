"""
Browser rules: which sites may be opened, what an action on a page would do, and what must never be shown or stored.

Everything here is decided by code from FACTS read out of the page (element kind, label, form), never from what the
model says an action does. Two separate permissions:
  1. SITE ACCESS: reading a site. Asked once per site and task, or allowed for the session, or listed in
     NELLY_BROWSER_SITES. It allows looking, following links, searching and filling fields. Nothing more.
  2. CONSEQUENTIAL ACTIONS (send, submit, buy, delete, change data): asked EVERY time, whatever the site, the mode or
     --allow-task say.
Passwords, codes and card numbers are never typed by NELLY and never reach the model: the user enters them.

The Gate (graph/safety_port.py) applies floor() on top of ANY safety module, so a permissive module cannot skip it.
"""
import hashlib
import os
import re
from urllib.parse import urlsplit

READ, INPUT, UNKNOWN, CONSEQUENTIAL, SECRET = "read", "input", "unknown", "consequential", "secret"
EFFECTS = (READ, INPUT, UNKNOWN, CONSEQUENTIAL, SECRET)
STRATEGY = "browser_adapter"


# ---------------------------------------------------------------- sites and addresses
def site_of(url) -> str:
    """"https://www.Example.com:443/x?y" -> "example.com". "" for anything that is not a plain http(s) address."""
    try:
        u = urlsplit(str(url or "").strip())
        host, port = (u.hostname or "").lower().rstrip("."), u.port
    except ValueError:
        return ""
    if u.scheme.lower() not in ("http", "https") or not host:
        return ""
    host = host[4:] if host.startswith("www.") else host
    return host if port in (None, 80, 443) else f"{host}:{port}"


def url_problem(url) -> str:
    """Why this address may never be opened, or ""."""
    text = str(url or "").strip()
    if not site_of(text):
        return "only http and https addresses can be opened"
    u = urlsplit(text)
    if u.username or u.password:
        return "the address contains a user name or password"
    return ""


def listed_site(site: str) -> bool:
    """In NELLY_BROWSER_SITES (an entry covers its subdomains)."""
    for entry in os.getenv("NELLY_BROWSER_SITES", "").split(","):
        entry = entry.strip().lower()
        entry = site_of(entry) or site_of("https://" + entry) if entry else ""
        if entry and (site == entry or site.endswith("." + entry)):
            return True
    return False


def safe_url(url) -> str:
    """An address that may be logged or shown to the model: host and path only, token-like path parts masked."""
    site = site_of(url)
    if not site:
        return ""
    parts = [("[id]" if len(p) >= 20 or "@" in p or "%40" in p else p) for p in urlsplit(str(url)).path.split("/")]
    return site + "/".join(parts)


# ---------------------------------------------------------------- secrets
_SECRET_FIELD = re.compile(
    r"pass(word|wd|code|phrase)?\b|\bpwd\b|\bpin\b|\botp\b|one.?time|verification code|security code|auth.*code|"
    r"\bcvv|\bcvc|card.?(number|no)|\biban\b|account number|\bssn\b|social security|national id|secret|api.?key|token|"
    r"كلمة (ال)?(سر|مرور)|الرقم السري|رمز (ال)?(تحقق|تاكيد|تأكيد)|رقم (ال)?(بطاقة|بطاقه|حساب)|الرقم القومي", re.I)
_LONG_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
MASK = "[hidden]"


def is_secret_field(facts: dict) -> bool:
    if facts.get("type") == "password":
        return True
    auto = str(facts.get("autocomplete") or "").lower()
    if any(x in auto for x in ("password", "one-time-code", "cc-")):
        return True
    if not facts.get("editable"):
        return False
    return any(_SECRET_FIELD.search(re.sub(r"[_\-]+", " ", str(facts.get(k) or ""))) for k in ("label", "name"))


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def scrub(text) -> str:
    """Page text without credentials, long tokens and card numbers. Used before the model, the trace or the store."""
    from gateway.trace import _scrub_secrets                         # noqa: PLC0415  (same patterns as the trace)
    out = _LONG_TOKEN.sub(MASK, _scrub_secrets(str(text or "")))
    return _CARD.sub(lambda m: MASK if _luhn(re.sub(r"\D", "", m.group())) else m.group(), out)


# ---------------------------------------------------------------- what an action does
_WORDS = ("send", "submit", "post", "publish", "reply", "share", "forward", "invite", "upload", "buy", "pay", "purchase",
          "checkout", "order", "book", "reserve", "subscribe", "unsubscribe", "donate", "transfer", "withdraw", "delete",
          "remove", "erase", "discard", "clear", "reset", "deactivate", "archive", "save", "update", "edit", "change",
          "confirm", "accept", "agree", "approve", "authorize", "allow", "grant", "apply", "register", "signup",
          "create", "add", "install", "uninstall", "follow", "unfollow", "like", "vote", "report", "block", "logout",
          "إرسال", "ارسال", "أرسل", "ارسل", "نشر", "رد", "مشاركة", "شراء", "اشتري", "اشتر", "ادفع", "دفع", "اطلب",
          "حجز", "اشتراك", "تحويل", "حذف", "احذف", "امسح", "مسح", "إزالة", "ازالة", "حفظ", "احفظ", "تعديل", "تحديث",
          "تأكيد", "تاكيد", "موافق", "أوافق", "اوافق", "قبول", "تسجيل", "إنشاء", "انشاء", "إضافة", "اضافة", "إلغاء")
_PHRASES = ("sign up", "sign out", "log out", "place order", "check out", "move to trash")
# Buttons that only change what is SHOWN. Any other button has an unknown effect and is asked about.
_VIEW_ONLY = re.compile(r"^(search|find|go|menu|open menu|next|previous|prev|back|close|show|hide|more|show more|see more|"
                        r"load more|read more|expand|collapse|filter|filters|sort|view|details|tab|play|pause|mute|"
                        r"بحث|ابحث|القائمة|التالي|السابق|رجوع|إغلاق|اغلاق|المزيد|عرض|عرض المزيد|تصفية|ترتيب)$", re.I)


def _label_says(label: str) -> str:
    text = str(label or "").casefold()
    words = set(re.findall(r"\w+", text))
    words |= {w[2:] for w in words if w.startswith("ال") and len(w) > 4}                 # "الحذف" -> "حذف"
    return next((w for w in _WORDS if w in words), "") or next((p for p in _PHRASES if p in text), "")


# A link only opens a page, so its words say little ("Book reviews", "How to change a tyre"). It is asked about when its
# short label names an act, or when its address does one (/logout, ?action=delete).
_LINK_ACT = re.compile(r"\b(delete|remove|unsubscribe|deactivate|log ?out|sign ?out|confirm|approve|accept|buy now|pay|place order|"
                       r"uninstall|withdraw|transfer)\b|حذف|احذف|الغاء الاشتراك|إلغاء الاشتراك|تسجيل الخروج|تاكيد|تأكيد|ادفع|اشتر", re.I)
_ADDRESS_ACT = re.compile(r"[/?&=](delete|remove|unsubscribe|deactivate|log-?out|sign-?out|confirm|approve|destroy|purchase|"
                          r"place-?order)(?=$|[/?&=#.])", re.I)
_SENDS = re.compile(r"\b(send|message|post|reply|comment|submit|publish|share|tweet|ask)\b|ارسل|أرسل|إرسال|ارسال|رساله|رسالة|تعليق|انشر|نشر", re.I)
_SEARCH_FIELD = re.compile(r"\bsearch|^(q|s|k|query|keywords?|field keywords)$|بحث|ابحث", re.I)


def address_acts(url) -> bool:
    """Opening this address already does something (a logout or delete link)."""
    u = urlsplit(str(url or ""))
    return bool(_ADDRESS_ACT.search(f"{u.path}?{u.query}"))


def _search_form(form: dict) -> bool:
    """A form that only asks a question: GET, with a search field and no other text to fill in, and no secret field."""
    return bool(form) and form.get("method") == "get" and bool(form.get("search")) and not form.get("secret") \
        and not form.get("others")


def _searches(facts: dict) -> bool:
    """Enter in this field starts a search: a search form, or a search field on a page that uses no form for it."""
    form = facts.get("form") or {}
    if not facts.get("editable") or _SENDS.search(str(facts.get("label") or "")):       # "Search or send a message"
        return False
    if form:
        return _search_form(form)
    return facts.get("type") == "search" or facts.get("role") == "searchbox" or any(
        _SEARCH_FIELD.search(re.sub(r"[_\-]+", " ", str(facts.get(k) or ""))) for k in ("label", "name"))


def effect_of(action: str, facts: dict, params: dict = None) -> tuple:
    """(effect, why) of one action on one element, from page facts. Unclear cases go to the stricter side."""
    facts, params = facts or {}, params or {}
    label = str(facts.get("label") or "")[:80]
    form = facts.get("form") or {}
    if action == "navigate":
        return READ, "opens a page"
    if action in ("type", "select"):
        if is_secret_field(facts):
            return SECRET, f"'{label}' is a password, code or card field: only the user fills it in"
        return INPUT, f"fills in '{label}'"
    if action == "press":
        keys = [str(k).lower() for k in params.get("keys") or []]
        if "enter" in keys:
            if _searches(facts):
                return READ, "starts a search"
            return CONSEQUENTIAL, f"presses Enter in '{label or 'the page'}', which can send or submit"
        if not facts.get("editable") and any(k in ("delete", "backspace") for k in keys):
            return CONSEQUENTIAL, "presses a delete key outside a text field"
        return (INPUT if facts.get("editable") else READ), f"presses {'+'.join(keys)}"
    if action == "click":
        if facts.get("kind") == "link" and facts.get("href_ok"):
            act = _LINK_ACT.search(label) if len(label.split()) <= 4 else None
            if act or facts.get("href_acts"):
                return CONSEQUENTIAL, f"follows the link '{label}', which may {act.group(0).lower() if act else 'do something'}"
            return READ, f"follows the link '{label}'"
        word = _label_says(label)
        submits = bool(facts.get("submits"))
        if submits and _search_form(form) and (not word or _VIEW_ONLY.match(label.strip())):
            return READ, "starts a search"
        if word:
            return CONSEQUENTIAL, f"clicks '{label}' ({word})"
        if submits:
            return CONSEQUENTIAL, f"clicks '{label or 'a button'}', which submits a form"
        if facts.get("editable") or facts.get("kind") in ("tab", "option", "radio"):
            return INPUT, f"selects '{label}'"
        if facts.get("kind") == "button" and _VIEW_ONLY.match(label.strip()):
            return READ, f"clicks '{label}'"
        return UNKNOWN, f"clicks '{label or 'an element without a name'}': what it does is not known"
    return CONSEQUENTIAL, f"unknown browser action {action!r}"


def stable_id(site: str, facts: dict) -> str:
    """The same control across looks (ids are renumbered every look): an approval for one control can then never be
    reused for another one that got its number."""
    form = facts.get("form") or {}
    key = "|".join(str(x) for x in (site, facts.get("kind"), facts.get("type"), facts.get("name"), facts.get("label"),
                                    facts.get("href_key"), form.get("method"), form.get("key"), facts.get("nth")))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- the gate's part
def is_browser(request: dict) -> bool:
    return request.get("strategy") == STRATEGY


def floor(decision: dict, request: dict, site_allowed: bool) -> dict:
    """The least strict answer a browser request may get. It can only make a safety module's answer stricter."""
    if decision.get("decision") in ("blocked", "rejected"):
        return decision
    facts = request.get("browser") if isinstance(request.get("browser"), dict) else {}
    site, effect, why = facts.get("site"), facts.get("effect"), str(facts.get("why") or "")

    def answer(word, reason, **extra):
        return {**decision, "decision": word, "reason": reason, "policy_id": "browser-policy", **extra}
    if not site or effect not in EFFECTS:
        return answer("blocked", "browser request without page facts")
    if effect == SECRET:
        return answer("blocked", why)
    if request.get("action_type") == "navigate":
        problem = url_problem((request.get("parameters") or {}).get("url"))
        if problem or site_of(request["parameters"]["url"]) != site:
            return answer("blocked", problem or "the address does not match the site that was checked")
        return decision if site_allowed else answer(
            "needs_user_approval", f"open and read {site} (sending, buying, deleting and changing data still ask "
                                   f"separately)", always_ask=False, site_access=True)
    if not site_allowed:
        return answer("blocked", f"{site} was not approved")
    if effect == CONSEQUENTIAL:
        return answer("needs_user_approval", f"on {site}: {why}", always_ask=True)
    if effect == UNKNOWN and decision.get("decision") == "approved":
        return answer("needs_user_approval", f"on {site}: {why}", always_ask=False)
    return decision
