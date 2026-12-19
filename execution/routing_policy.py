"""
Which executor runs a plan step. Decided here, by code, right before the step starts. The user is never asked.

  playwright  web work: any site, in NELLY's own browser. WHICH sites may be opened is a separate rule
              (graph/browser_policy.py), and so is what may be done there
  desktop     Windows apps, and everything in a browser the USER has open or names (their tabs, logins, extensions)

The planner's label ("browser" / "native") is only a proposal. It is corrected in both directions:
  * the user talks about their own browser or an open tab -> desktop, whatever the planner said
  * the planner sent ordinary web work to a browser program the user never mentioned -> playwright
A choice is final for the step. Nothing here, in the router or in a re-plan moves a failed step to the other executor.

When Playwright cannot be used (switched off, or not installed), web work does NOT go to the desktop executor: the step
gets the backend "none" and stops with a clear message. The only exception is an explicit "allow" from the configured
safety policy (graph/safety_port.Gate.authorize_backend_fallback); the mock never allows it.
"""
import re

from execution.backends import DESKTOP, PLAYWRIGHT, playwright_unavailable

BROWSERS = ("chrome", "edge", "firefox", "brave")
_AR = {"كروم": "chrome", "ايدج": "edge", "فايرفوكس": "firefox", "بريف": "brave"}

# --- what the user calls their own. Text is normalised first (lower case, Arabic letter variants unified)
_PLACE = r"(?:tab|tabs|window|windows|page|pages|site|website|webpage|chat|form|email|video|article)"
_OWN = [re.compile(p) for p in (
    r"\bmy (?:\w+ ){0,2}(?:browser|chrome|edge|firefox|brave|tabs?|browser windows?)\b",
    r"\b(?:the )?user'?s (?:\w+ ){0,2}(?:browser|chrome|edge|firefox|brave|tabs?|windows?)\b",
    rf"\b(?:current|active|already open|opened|existing) (?:\w+ )?{_PLACE}\b",
    # a bare command can only mean what is in front of the user now
    r"^ ?(?:please )?(?:scroll|refresh|reload|zoom|go back)\b|\b(?:link|button|picture|field|comment)s? here\b|^ ?(?:انزل|اطلع) (?:تحت|فوق)",
    # a definite tab or window exists already ("the Gmail tab", "the previous tab"); "a new tab" does not
    r"\b(?:this|that|the|next|previous|last|other|first|second) (?!new\b|windows \d)(?:\w+ ){0,2}(?:tabs?\b|window(?=$|[^\w ]| (?:and|that|i|next|on|to|with|is|which)\b))",
    rf"\b{_PLACE} (?:that'?s? |which )?(?:is |are |was )?(?:already |currently )?(?:open|opened)\b",
    r"\b(?:i have|i've got|i've|i left|i already have|i got) (?:\w+ ){0,4}?(?:open|opened)\b",
    r"\b(?:i opened|i'm on|i am on|i'm looking at|i am looking at|i'm reading|i am reading|in front of me|on my screen)\b",
    r"\b(?:i'm|i am|already) (?:logged|signed) in(?:to)?\b|\bbrowser (?:that )?i(?:'m| am| was)? (?:using|use|have)\b",
    r"متصفحي|(?:المتصفح|البراوزر) (?:بتاعي|عندي|المفتوح|اللي)",
    r"(?:التاب|التابه|التبويب|التبويبه|الصفحه|الموقع|الشباك|النافذه|الويندو) (?:دي|ده|دا|هذه|هذا|المفتوحه|المفتوح|الحاليه|الحالي|اللي)",
    r"(?:^|[ وبفك])(?:ال|لل|بال|وال|فال)(?:تاب|تبويب|تبويبه|تابات)(?= |$)",
    r"(?:تاب|تبويب|تبويبه|صفحه|نافذه|متصفح|كروم|ايدج|فايرفوكس) (?:ال)?(?:مفتوح|مفتوحه)",
    r"(?:انا|كنت|عندي) (?:\w+ )?(?:فاتح|فاتحه)|انا (?:علي|في) (?:ال)?(?:صفحه|موقع|تاب)|اللي (?:انا )?(?:بقراه|بقراها|بتفرج|شايفه|شايفها)",
    r"(?:شغال|شغاله|معروض|ظاهر) (?:عندي|قدامي)",
    r"(?:اللي|التي|الذي) (?:انا )?(?:فاتح|فاتحه|فاتحها|فتحته|فتحتها|مفتوح|مفتوحه|قدامي)|(?:مفتوح|مفتوحه|فاتحه|فاتح) عندي|قدامي",
)]
# "this page" means the open one, unless an address follows ("this site: example.com")
_HERE = [re.compile(p) for p in (r"\b(?:this|the open) (?:web ?)?(?:page|site|website|article|email|video)\b",
                                 r"(?:هذه|هذا) (?:الصفحه|الموقع|المقال|الفيديو)")]
# a browser program named as the place to work in is a Windows application. "news about Chrome" is not
_NAMED = [(re.compile(rf"(?:\b(?:in|on|use|using|open|launch|start|with|from|through|via)(?: the| my| google| microsoft)*|"
                      rf"\bgoogle|\bmicrosoft) ({'|'.join(BROWSERS)})\b(?! (?:extension|store|update|version|release|os\b))"), 1),
          (re.compile(rf"(?:في|علي|من|افتح|استخدم|شغل) (?:ال|جوجل |متصفح )*({'|'.join(_AR)})"), 1)]
_HOW_TO = re.compile(r"\bhow (?:do i|do you|to|can i|does)\b|ازاي|كيف")     # a question ABOUT a browser, to be looked up
_PLANNER_SAYS = re.compile(r"\buser'?s\b|\balready open\b|\bexisting (?:\w+ )?(?:tab|window|browser|page)\b")
_AVOID = re.compile(r"\b(?:not|don't|do not|never|without|instead of)\b[^.,;]{0,25}$|(?:مش|بدون|متستخدمش|لا تستخدم)[^.,،]{0,20}$")
_ADDRESS = re.compile(r"https?://|\b[\w-]+\.(?:com|org|net|edu|gov|io|eg|co|info|dev|ai|app|me)\b")
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»|(?<!\w)'[^']*'(?!\w)")
_QUESTION = re.compile(r"\(Question asked: .*? Answer from the user: (.*)\)\s*$", re.S)
_SPLIT = re.compile(r"[.;!?؟](?=\s|$)|[,،\n]|\band then\b|\bthen\b|\bafter that\b|\band also\b|\bثم\b|\bوبعدين\b|\bبعد كده\b|\bوبعد كده\b")
# parts of a browser program that are not a web page: NELLY's own browser has nothing to do there
_PROGRAM_PART = re.compile(r"\b(?:extensions?|bookmarks?|favou?rites|browser settings|browsing history|incognito|private window|"
                           r"downloads? (?:folder|bar|list)|save as|print dialog|file dialog|password manager)\b")
# the same service under its Arabic name, so that a step can be matched with the part of the request it comes from
_SAME = {"جيميل": "gmail", "امازون": "amazon", "يوتيوب": "youtube", "فيسبوك": "facebook", "واتساب": "whatsapp", "جوجل": "google",
         "تويتر": "twitter", "لينكدان": "linkedin", "لينكدين": "linkedin", "ويكيبيديا": "wikipedia", "نون": "noon",
         "جيتهاب": "github", "نوتباد": "notepad", "انستجرام": "instagram"}
_COMMON = {"browser", "tab", "tabs", "page", "open", "website", "site", "web", "my", "have", "search", "read", "find", "user",
           "users", "window", "that", "this", "it", "for", "from", "get", "go", "look", "up", "at", "is", "by"}


def _norm(text) -> str:
    from vision.adapter import _norm_text                           # noqa: PLC0415
    return " ".join(_norm_text(str(text or "").replace("’", "'")).replace("ة", "ه").split())


def user_words(goal: str) -> str:
    """The user's own words: without the question NELLY asked, and without quoted text (a message to send, a title)."""
    goal = str(goal or "")
    m = _QUESTION.search(goal)
    if m:
        goal = f"{goal[:m.start()]}. {m.group(1)}"
    return _QUOTED.sub(" ", goal)


def _hit(pattern, text):
    return next((m for m in pattern.finditer(text) if not _AVOID.search(text[:m.start()])), None)


def owned(text) -> str:
    """Why this text is about the user's own browser or open tab, or ""."""
    t = _norm(text)
    if _HOW_TO.search(t) and not re.search(r"\bmy\b|\bthis\b|بتاعي|عندي|دي\b", t):
        return ""
    for p in _OWN:
        m = _hit(p, t)
        if m:
            return m.group(0).strip()
    for p, group in _NAMED:
        m = _hit(p, t)
        if m:
            return m.group(group)
    if not _ADDRESS.search(t):
        for p in _HERE:
            m = _hit(p, t)
            if m:
                return m.group(0).strip()
    return ""


def named_browser(text) -> str:
    """The browser program the user names as the place to work in ("chrome"), or ""."""
    t = _norm(text)
    for p, group in _NAMED:
        m = _hit(p, t)
        if m:
            return _AR.get(m.group(group), m.group(group))
    return next((b for b in BROWSERS if re.search(rf"\bmy (?:\w+ )?{b}\b", t)), "")


def _tokens(text) -> set:
    from vision.adapter import tokens                               # noqa: PLC0415
    found = {_SAME.get(w, w) for w in tokens(text)}
    found |= {_SAME[w[1:]] for w in found if w[:1] in "وبل" and w[1:] in _SAME}
    return found - _COMMON


def _names_a_place(text) -> bool:
    return bool(_ADDRESS.search(_norm(text)) or _tokens(text) & set(_SAME.values()))


def _node_text(node: dict) -> str:
    return " . ".join([str(node.get("node") or ""), str(node.get("flag") or ""), *[str(s) for s in node.get("steps") or []]])


def user_owned(goal: str, node: dict) -> str:
    """Why this step belongs to the user's own browser, or "". A request can mix both ("search Amazon, then paste it in
    the Gmail tab I have open"), so the step is matched with the part of the request it comes from. When that is not
    clear, the user's own browser wins: NELLY's browser would not see that tab anyway."""
    claims, carried = [], ""
    for part in (p for p in _SPLIT.split(user_words(goal)) if p.strip()):
        why = owned(part)
        if why and not _tokens(part) - set(BROWSERS) - set(_AR):
            claims = [(p, w or why) for p, w in claims]             # "find a hotel, use my browser": it is about all of it
        # "I have Amazon open, find a laptop there": what follows is in the same place until another one is named
        carried = why or ("" if _names_a_place(part) else carried)
        claims.append((part, carried))
    if not any(why for _, why in claims):
        # Second net: the planner understood it although the words above did not match. It is told to write "the user's"
        m = _PLANNER_SAYS.search(_norm(_QUOTED.sub(" ", _node_text(node))))
        return f"the plan says: {m.group(0)}" if m else ""
    mine = _tokens(_node_text(node))
    best = max((len(mine & _tokens(p)) for p, _ in claims), default=0)
    if best and all(not why for p, why in claims if len(mine & _tokens(p)) == best):
        return ""                                                  # it clearly comes from another part
    return next(why for p, why in claims if why)


NO_BACKEND = "none"        # no executor may run the step: the step stops and the user is told why


def choose(goal: str, node: dict) -> dict:
    """The authoritative backend for one plan step, decided before it runs:
        {"backend": "desktop" | "playwright" | "none", "app", "reason", "corrected"[, "error_code", "fallback"]}
    `app` is None when the planner's app stays as it is. `reason` is fixed text: never the user's words.

    The step is classified by what it needs, whatever the planner labelled it:
      a Windows application, the user's own browser or open tab, a part of the browser program -> desktop
      web work in NELLY's own browser -> playwright, only when it can be used. Otherwise "none" (an explicit failure),
      unless the safety policy explicitly allows the desktop executor for it (`fallback` records that answer)."""
    from knowledge.apps import app_key                              # noqa: PLC0415
    label = node.get("worker", "native")

    def answer(backend, reason, app=None):
        return {"backend": backend.name, "reason": reason, "app": app,
                "corrected": (backend is PLAYWRIGHT) != (label == "browser")}
    app = str(node.get("app") or "")
    is_browser = app_key(app) in BROWSERS or app.strip().lower() in ("browser", "web browser", "web")
    own_app = named_browser(user_words(goal)) or (app if app_key(app) in BROWSERS else "Browser")
    if label != "browser" and not is_browser:
        return answer(DESKTOP, "a Windows application")
    if label == "browser" and app_key(app) and not is_browser:
        # the planner said "browser" but the step's app is a Windows program in the catalog (Notepad, WhatsApp...)
        return answer(DESKTOP, "a Windows application")
    if user_owned(goal, node):
        return answer(DESKTOP, "the user's own browser or open tab", own_app)
    if label != "browser" and _PROGRAM_PART.search(_norm(_node_text(node))):
        return answer(DESKTOP, "a part of the browser program, not a web page")
    missing = playwright_unavailable()
    if not missing:
        return answer(PLAYWRIGHT, "web work in NELLY's own browser", "Browser")
    code, why = missing
    allowed = fallback_authorization(node, code)
    if allowed["authorized"]:
        return {**answer(DESKTOP, f"web work on the desktop executor: Playwright is unavailable ({code}) and the safety "
                                  f"policy allowed it", own_app), "error_code": code, "fallback": allowed}
    return {"backend": NO_BACKEND, "app": None, "corrected": False, "error_code": code, "fallback": allowed,
            "reason": f"{why}. NELLY does not move web work to the desktop executor unless the safety policy allows it"}


def fallback_authorization(node: dict, code: str) -> dict:
    """The safety policy's answer to "may this web step run on the desktop executor instead?". Only an explicit yes
    counts; the request carries no user words. {"authorized": bool, "reason", "policy"}."""
    from graph.safety_port import get_safety                        # noqa: PLC0415
    request = {"kind": "backend_fallback", "from": PLAYWRIGHT.name, "to": DESKTOP.name, "why": code,
               "node_id": node.get("id"), "application": str(node.get("app") or "")[:80]}
    try:
        return get_safety().authorize_backend_fallback(request)
    except Exception as e:                                          # noqa: BLE001  (no answer is a no)
        return {"authorized": False, "policy": "unknown", "reason": f"the safety policy could not be asked ({type(e).__name__})"}


def open_browser(app: str) -> tuple:
    """(app to use, question or None) for a step in the user's own browser. A program the user named is used as it is;
    otherwise the one that has a window open. With none or several open, only the user knows which tab they mean."""
    from knowledge.apps import app_key                              # noqa: PLC0415
    from execution.desktop_adapter import _app_windows, live_requested   # noqa: PLC0415
    if not live_requested():
        return (app if app_key(app) else "Chrome"), None
    found = [b for b in BROWSERS if _app_windows(b)]
    if app_key(app) in found or (app_key(app) and not found):
        return app, None
    if len(found) == 1:
        return found[0], None
    if not found:
        return app, "I cannot find an open browser window. Open the page you mean, then ask me again."
    return app, f"The page you mean: is it open in {' or '.join(b.capitalize() for b in found)}?"
