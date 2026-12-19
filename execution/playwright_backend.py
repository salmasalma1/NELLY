"""
Playwright backend: web pages in NELLY's OWN browser. Off unless NELLY_PLAYWRIGHT=1.

    BROWSER.look()         -> what is on the page, as plain facts (no screenshot)
    BROWSER.execute(req)   -> one approved ExecutionRequest, result = 04_ExecutionResult
    BROWSER.close()        -> ends the browser; called after every task and at exit

  * one permanent thread owns Playwright (its objects must not be used from another thread)
  * it opens only sites in `allowed`, which the worker fills after the user agreed. A main-page request to any other
    site is stopped before it is sent; after a redirect to another site nothing is read from that page
  * elements are kept as browser handles and compared with what was seen before they are used; a changed page is
    refused as "stale_target", never clicked by position
  * stop closes the browser at once, which also ends an action that is still running
  * pop-up questions ("Are you sure?") are always answered No; downloads are refused
  * it never falls back to the desktop executor, and it never judges success
"""
import asyncio
import atexit
import os
import sys
import threading
import time

from graph import browser_policy as policy
from graph import control

STRATEGY = "playwright"
ACTION_MS = 5000                         # finding and using one element
PAGE_MS = 20000                          # opening an address
OP_LIMIT_S = 40.0                        # one whole operation, whatever happens inside
MAX_ELEMENTS, MAX_LINES = 250, 150
KEYS = {"enter": "Enter", "tab": "Tab", "escape": "Escape", "esc": "Escape", "up": "ArrowUp", "down": "ArrowDown",
        "left": "ArrowLeft", "right": "ArrowRight", "pageup": "PageUp", "pagedown": "PageDown", "home": "Home",
        "end": "End", "backspace": "Backspace", "delete": "Delete", "ctrl": "Control", "shift": "Shift", "a": "a"}
INSTALL = ("the Playwright backend is on but cannot start: run  pip install -r requirements-browser.txt  and  "
           "python -m playwright install chromium  (or set NELLY_BROWSER_CHANNEL=msedge)")

SELECTOR = ("a[href], button, input:not([type=hidden]), textarea, select, summary, [contenteditable=''], "
            "[contenteditable=true], [role=button], [role=link], [role=textbox], [role=searchbox], [role=checkbox], [role=radio], "
            "[role=switch], [role=tab], [role=option], [role=menuitem], [role=combobox], [onclick]")

# Facts about a list of elements. It only reads. The value of a password field is never read.
FACTS_JS = """els => els.map(e => {
  const txt = x => (x || '').replace(/\\s+/g, ' ').trim();
  const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  if (!e.isConnected || r.width < 1 || r.height < 1 || s.visibility === 'hidden' || s.display === 'none') return null;
  const tag = e.tagName.toLowerCase(), role = (e.getAttribute('role') || '').toLowerCase();
  const type = (tag === 'input' || tag === 'button') ? (e.type || '').toLowerCase() : '';
  const buttonLike = ['submit', 'button', 'reset', 'image'].includes(type);
  const toggle = ['checkbox', 'radio'].includes(type) ? type : '';
  const editable = e.isContentEditable || tag === 'textarea' || tag === 'select' || role === 'textbox' || role === 'searchbox' ||
                   (tag === 'input' && !buttonLike && !toggle && type !== 'file');
  const by = (e.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean)
      .map(i => document.getElementById(i)).filter(Boolean).map(x => x.innerText).join(' ');
  const own = editable ? '' : (buttonLike && tag === 'input' ? e.value : e.innerText);
  const label = txt(e.getAttribute('aria-label')) || txt(by) || txt(e.labels && e.labels[0] && e.labels[0].innerText) ||
                txt(own) || txt(e.placeholder) || txt(e.title) || txt(e.getAttribute('alt')) ||
                txt((e.querySelector && e.querySelector('img[alt]') || {}).alt) || txt(e.name);
  const f = e.form || e.closest('form');
  let form = null;
  if (f) {
    const inputs = [...f.querySelectorAll('input, textarea')];
    const seeks = i => i.type === 'search' || /^(q|s|k|query|keywords?|field-keywords|.*search.*)$/i.test(i.name || '');
    form = {method: (f.getAttribute('method') || 'get').toLowerCase(), key: f.id || f.getAttribute('action') || '',
            search: f.getAttribute('role') === 'search' || !!f.closest('[role=search]') ||
                    inputs.some(seeks),
            others: inputs.filter(i => !seeks(i) && i !== (f.getAttribute('role') === 'search' ? inputs[0] : null) &&
                    (i.tagName === 'TEXTAREA' || ['text', 'email', 'tel', 'url', 'number'].includes(i.type))).length,
            secret: inputs.some(i => i.type === 'password')};
  }
  const kind = tag === 'a' || role === 'link' ? 'link' : toggle || (tag === 'select' || role === 'combobox' ? 'select' :
               editable ? 'input' : ['checkbox', 'radio', 'switch', 'tab', 'option', 'menuitem'].includes(role) ? role : 'button');
  return {tag, type, role, kind, editable, label: label.slice(0, 200), name: e.name || e.id || '',
          autocomplete: e.getAttribute('autocomplete') || '', disabled: !!e.disabled || e.getAttribute('aria-disabled') === 'true',
          checked: toggle || role === 'switch' ? !!(e.checked || e.getAttribute('aria-checked') === 'true') : null,
          href: tag === 'a' ? e.href : '', hasClick: !!e.getAttribute('onclick'),
          submits: !!f && (type === 'submit' || type === 'image'), form,
          options: tag === 'select' ? [...e.options].slice(0, 30).map(o => txt(o.text)) : null,
          value: type === 'password' ? null : (editable ? txt(tag === 'select' ? (e.selectedOptions[0] || {}).text :
                 ('value' in e ? e.value : e.innerText)).slice(0, 300) : null)};
})"""

SAME = ("kind", "type", "label", "name", "href", "submits", "disabled", "form", "secret")


class BrowserError(RuntimeError):
    """The browser could not do it. `code` is a reject code; `acted` = something may already have happened."""
    def __init__(self, code: str, message: str, acted: bool = False):
        super().__init__(message)
        self.code, self.acted = code, acted


class BrowserStopped(Exception):
    def __init__(self, acted: bool = False):
        super().__init__("stopped by the user")
        self.acted = acted


def _start_failure(e: Exception) -> str:
    """Why the browser did not start, from Playwright's own error: a missing browser program, a profile that another
    browser holds, or (when the error says neither) the error type with both possible fixes."""
    text = str(e).lower()
    if "executable doesn't exist" in text or "is not found at" in text or "please run the following command" in text:
        return (f"{INSTALL}. The browser program was not found (installed browsers are looked up through "
                f"PLAYWRIGHT_BROWSERS_PATH; 0 = inside .venv)")
    if "already in use" in text or "processsingleton" in text:
        return (f"the browser profile {profile_dir()} is in use by another browser (another NELLY run?): "
                f"close it, or set NELLY_BROWSER_PROFILE to another folder")
    return f"{INSTALL} ({type(e).__name__}; if the browser is installed, another NELLY using the same profile also causes this)"


def profile_dir() -> str:
    return os.path.expanduser(os.getenv("NELLY_BROWSER_PROFILE") or os.path.join("~", ".nelly", "browser-profile"))


class _Browser:
    def __init__(self):
        self.allowed = set()             # sites the user agreed to for this task
        self._loop = self._thread = self._pw = self._context = None
        self._lock = threading.Lock()
        self._pages, self._handles, self._facts = [], {}, {}
        self._look_id, self._count = None, 0
        self._acted = False              # the running operation has started to change the page
        self._refused_site = None        # a site the page tried to open without permission
        self.notes = []                  # pop-ups and downloads that were refused
        # Life-cycle events (start, context launch / reuse / failure, pages), for the trace. Facts only: no page text,
        # no address. Kept for the whole process; a caller reads the part added since it started.
        self.events = []

    def _event(self, name: str, **facts):
        self.events.append({"event": name, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), **facts})

    # ------------------------------------------------------------ thread
    def _start_thread(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
            self._loop = loop
            self._thread = threading.Thread(target=loop.run_forever, name="nelly-browser", daemon=True)
            self._thread.start()

    def _run(self, coroutine, limit: float = OP_LIMIT_S):
        """Run on the browser thread. Stop and the time limit close the browser, which ends whatever is running, and
        this call returns only when it really ended (the caller's locks stay held until then)."""
        self._start_thread()
        self._acted = False
        future, end, stopped = asyncio.run_coroutine_threadsafe(coroutine, self._loop), time.monotonic() + limit, False
        while True:
            try:
                return future.result(timeout=0.05)
            except BrowserError:
                if stopped:
                    raise BrowserStopped(self._acted) from None
                raise
            except Exception as e:                                       # noqa: BLE001
                if not future.done():                                    # only the 0.05 s passed
                    if control.cancelled() and not stopped:
                        stopped = True
                        asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
                        end = time.monotonic() + 10
                    elif time.monotonic() > end:
                        asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
                        future.cancel()
                        if stopped:
                            raise BrowserStopped(self._acted) from None
                        raise BrowserError("timeout", f"the browser did not answer within {limit:.0f} s", self._acted) from None
                    continue
                if stopped:
                    raise BrowserStopped(self._acted) from None
                raise self._as_error(e) from None

    def _as_error(self, e) -> BrowserError:
        """Playwright's own message may quote page text or an address, so only the kind of error is kept."""
        name = type(e).__name__
        if name == "TargetClosedError":
            return BrowserError("browser_closed", "the browser window was closed", self._acted)
        if name == "TimeoutError":
            return BrowserError("timeout", "the page did not react in time", self._acted)
        return BrowserError("browser_error", f"the browser reported {name}", self._acted)

    # ------------------------------------------------------------ life cycle (browser thread)
    async def _open(self):
        if self._context is not None:
            self._event("context.reused", pages=len(self._pages))
            return
        try:
            from playwright.async_api import async_playwright            # noqa: PLC0415
        except ImportError:
            self._event("playwright.unavailable", reason="the playwright package is not installed")
            raise BrowserError("backend_unavailable", INSTALL) from None
        from execution.backends import browser_visible                   # noqa: PLC0415
        folder = profile_dir()
        os.makedirs(folder, exist_ok=True)
        options = {"headless": not browser_visible(), "accept_downloads": False, "service_workers": "block"}
        if os.getenv("NELLY_BROWSER_PATH"):
            options["executable_path"] = os.environ["NELLY_BROWSER_PATH"]
        else:
            options["channel"] = os.getenv("NELLY_BROWSER_CHANNEL") or "chromium"
        launch = {"profile_dir": folder, "profile": "nelly-own", "headless": options["headless"],
                  "channel": options.get("channel"), "custom_executable": "executable_path" in options}
        try:
            self._pw = await async_playwright().start()
            self._event("playwright.started")
            self._context = await self._pw.chromium.launch_persistent_context(folder, **options)
        except Exception as e:                                           # noqa: BLE001
            self._event("context.launch_failed", error_type=type(e).__name__, **launch)
            await self._shutdown()
            raise BrowserError("backend_unavailable", _start_failure(e)) from None
        self._event("context.launched", **launch)
        self._context.set_default_timeout(ACTION_MS)
        self._context.set_default_navigation_timeout(PAGE_MS)
        await self._context.route("**/*", self._guard)
        self._context.on("page", self._new_page)
        for p in self._context.pages:
            self._new_page(p)
        if self._pages:
            self._event("page.opened_with_context", pages=len(self._pages))
        else:
            await self._context.new_page()

    def _new_page(self, page):
        if page in self._pages:
            return
        self._pages.append(page)
        self._event("page.created", pages=len(self._pages))
        page.on("dialog", lambda d: asyncio.ensure_future(self._say_no(d)))
        page.on("download", lambda d: asyncio.ensure_future(self._no_download(d)))

    async def _say_no(self, dialog):
        self.notes.append(f"a pop-up question ({dialog.type}) was answered No")
        try:
            await dialog.dismiss()
        except Exception:                                                # noqa: BLE001
            pass

    async def _no_download(self, download):
        self.notes.append("a download was refused")
        try:
            await download.cancel()
        except Exception:                                                # noqa: BLE001
            pass

    async def _guard(self, route):
        """Stops a page (not a picture or script inside it) from another site BEFORE the request is sent."""
        request = route.request
        try:
            main = request.is_navigation_request()
            if main:
                try:
                    main = request.frame.parent_frame is None
                except Exception:                                        # noqa: BLE001
                    pass                                                 # a brand-new tab has no frame yet: a main page
            if main:
                site = policy.site_of(request.url)
                if site not in self.allowed:
                    self._refused_site = site or "an address that is not http(s)"
                    await route.abort("aborted")             # the page that asked stays open
                    return
            await route.continue_()
        except Exception:                                                # noqa: BLE001  (the page is already gone)
            pass

    async def _shutdown(self):
        context, pw = self._context, self._pw
        self._context = self._pw = None
        self._pages, self._handles, self._facts, self._look_id = [], {}, {}, None
        for end in (context and context.close, pw and pw.stop):
            if end:
                try:
                    await asyncio.wait_for(end(), 10)
                except Exception:                                        # noqa: BLE001
                    pass

    def is_open(self) -> bool:
        return self._context is not None

    def close(self):
        """End the browser and forget the sites of this task. Safe to call any time, from any thread."""
        self.allowed.clear()
        self.notes = []
        self._refused_site = None
        if self._thread is None or not self._thread.is_alive() or self._context is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop).result(timeout=25)
        except Exception:                                                # noqa: BLE001  (closing never breaks a run)
            pass

    def _page(self):
        self._pages = [p for p in self._pages if not p.is_closed()]
        if not self._pages:
            raise BrowserError("browser_closed", "the browser has no open page")
        return self._pages[-1]                                           # the newest tab is the one to work in

    # ------------------------------------------------------------ look
    def look(self) -> dict:
        """{"site", "page", "title", "look_id", "elements": [...], "text": [...]}; for a page of a site that is not
        allowed ONLY {"site", "permission_needed": True}; for an empty browser {"site": ""}."""
        return self._run(self._look())

    async def _read(self, frame):
        handles = (await frame.query_selector_all(SELECTOR))[:MAX_ELEMENTS]
        facts = await frame.evaluate(FACTS_JS, handles) if handles else []
        return [(h, f) for h, f in zip(handles, facts) if f]

    async def _look(self):
        await self._open()
        page = self._page()
        self._handles, self._facts, self._look_id = {}, {}, None
        refused, self._refused_site = self._refused_site, None
        if refused:
            if len(self._pages) > 1 and not policy.site_of(page.url):
                await page.close()                                       # the empty tab it tried to open
            return {"site": refused, "permission_needed": True, "can_ask": "http" not in refused}
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=ACTION_MS)
        except Exception as e:                                           # noqa: BLE001
            if type(e).__name__ != "TimeoutError":
                raise
        site = policy.site_of(page.url)
        if not site:
            return {"site": ""}
        if site not in self.allowed:
            return {"site": site, "permission_needed": True, "can_ask": True}
        found, lines, seen = [], [], {}
        for frame in page.frames:
            if frame is not page.main_frame and policy.site_of(frame.url) not in ("", site):
                continue                                                 # a frame of another site: not approved, not read
            try:
                found += await self._read(frame)
                lines += str(await frame.evaluate("document.body ? document.body.innerText : ''")).splitlines()
            except Exception as e:                                       # noqa: BLE001
                if type(e).__name__ == "TargetClosedError":
                    raise
        self._count += 1
        self._look_id = f"web{self._count}"
        elements = []
        for h, f in found[:MAX_ELEMENTS]:
            f = self._finish(f, seen, site)
            eid = f"e{len(elements) + 1}"
            self._handles[eid], self._facts[eid] = h, f
            elements.append({"id": eid, **f})
        text = list(dict.fromkeys(" ".join(x.split()) for x in lines if x.strip()))[:MAX_LINES]
        if policy.site_of(page.url) != site:                             # it moved on while it was being read
            return await self._look()
        return {"site": site, "page": policy.safe_url(page.url), "title": policy.scrub(await page.title())[:200],
                "look_id": self._look_id, "elements": elements, "text": [policy.scrub(t)[:300] for t in text]}

    @staticmethod
    def _finish(f: dict, seen: dict, site: str) -> dict:
        """Adds what code decides about an element, and removes what must not leave this file (a secret's value, the
        full link address)."""
        href = f.pop("href", "")
        scripted = f.pop("hasClick", False)
        f["href_ok"] = bool(href) and not policy.url_problem(href) and not scripted
        f["href_acts"] = policy.address_acts(href)
        f["href_key"] = policy.safe_url(href)
        f["href"] = hash(href)                                           # only to notice a change; never shown
        f["secret"] = policy.is_secret_field(f)
        f["value"] = None if f["secret"] else (policy.scrub(f["value"]) if f.get("value") else f.get("value"))
        f["label"] = policy.scrub(f["label"])
        key = (f["kind"], f["label"], f["name"], f["href_key"])
        seen[key] = f["nth"] = seen.get(key, -1) + 1
        f["stable_id"] = policy.stable_id(site, f)
        return f

    # ------------------------------------------------------------ act
    def execute(self, req: dict) -> dict:
        t0 = time.time()
        facts = req.get("browser") or {}

        def result(status, code=None, error=None, acted=False):
            return {"action_id": req.get("action_id"), "task_id": req.get("task_id"), "status": status,
                    "verification_status": "not_verified", "strategy_used": STRATEGY,
                    "duration_ms": int((time.time() - t0) * 1000), "error": error, "screenshot_after_ref": None,
                    "output": {"dry_run": False, "reject_code": code, "site": facts.get("site"),
                               "may_have_acted": bool(acted)}}
        if control.cancelled():
            return result("cancelled", error="stopped before acting")
        from execution.desktop_adapter import live_requested             # noqa: PLC0415
        if not live_requested():
            return result("blocked", "dry_run", "real actions are off (NELLY_LIVE_INPUT=1 turns them on)")
        if facts.get("effect") not in policy.EFFECTS or facts["effect"] == policy.SECRET:
            return result("blocked", "not_allowed", "this action is never run by NELLY")
        if facts.get("site") not in self.allowed:
            return result("blocked", "site_not_allowed", f"{facts.get('site')} was not approved")
        try:
            self._run(self._act(req))
            return result("success", acted=True)
        except BrowserStopped as e:
            return result("cancelled", error="stopped by the user", acted=e.acted)
        except BrowserError as e:
            before = e.code in ("stale_target", "bad_request", "backend_unavailable", "site_not_allowed")
            return result("blocked" if before else "failed", e.code, f"{e.code}: {e}", e.acted)

    async def _target(self, req):
        """The element that was seen and approved, or a refusal when the page is not the same any more."""
        eid, page, expected = req.get("target_element_id"), self._page(), (req.get("browser") or {}).get("site")
        if policy.site_of(page.url) != expected:
            raise BrowserError("stale_target", "the page moved to another site")
        if eid is None:
            return None
        if req.get("observation_id") != self._look_id or eid not in self._handles:
            raise BrowserError("stale_target", "the page was read again since this element was chosen")
        handle, old = self._handles[eid], self._facts[eid]
        frame = await handle.owner_frame()
        now = (await frame.evaluate(FACTS_JS, [handle]))[0] if frame else None
        if now is None:
            raise BrowserError("stale_target", "the element is not on the page any more")
        now = self._finish(now, {}, expected)
        if any(now.get(k) != old.get(k) for k in SAME):
            raise BrowserError("stale_target", "the element changed since it was chosen")
        return handle

    async def _act(self, req):
        params, action = req.get("parameters") or {}, req.get("action_type")
        if action == "navigate":
            url = str(params.get("url") or "")
            if policy.url_problem(url) or policy.site_of(url) not in self.allowed:
                raise BrowserError("site_not_allowed", "this address may not be opened")
            await self._open()
            self._acted = True
            try:
                await self._page().goto(url, wait_until="domcontentloaded")
            except Exception:                                            # noqa: BLE001
                if self._refused_site:
                    return                                               # sent on to another site: the next look asks
                raise
            return
        await self._open()
        handle = await self._target(req)
        if action == "press":
            keys = [KEYS.get(str(k).lower()) for k in params.get("keys") or []]
            if not keys or None in keys:
                raise BrowserError("bad_request", f"these keys are not available in the browser: {params.get('keys')}")
            self._acted = True
            await (handle.press("+".join(keys)) if handle else self._page().keyboard.press("+".join(keys)))
        elif handle is None:
            raise BrowserError("bad_request", f"{action} needs an element")
        elif action == "click":
            await handle.click(trial=True)                               # visible, enabled, not covered; no click yet
            self._acted = True
            await handle.click()
        elif action == "type":
            self._acted = True
            await handle.fill(str(params.get("text") or ""))
        elif action == "select":
            self._acted = True
            await handle.select_option(label=str(params.get("option") or ""))
        else:
            raise BrowserError("bad_request", f"unknown browser action {action!r}")
        await asyncio.sleep(0.4)                                         # let the page start to react; the look waits


BROWSER = _Browser()
atexit.register(BROWSER.close)
