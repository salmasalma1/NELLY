"""
Log in to a site in NELLY's own browser. NELLY never types or sees your password: you type it, in a normal window.

    python tools/browser_login.py https://example.com

The window uses the same profile as the Playwright backend (NELLY_BROWSER_PROFILE), so the login is there the next
time NELLY opens the site. Close the window when you are done. NELLY reads nothing while this window is open.
The profile folder then holds your login cookies: never share it or put it in git. Delete the folder to log out.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv) -> int:
    from execution.playwright_backend import INSTALL, profile_dir
    from graph.browser_policy import site_of, url_problem
    url = argv[0] if argv else ""
    url = url if "://" in url or not url else "https://" + url
    if not url or url_problem(url):
        print("usage: python tools/browser_login.py https://example.com")
        return 2
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        print(INSTALL)
        return 1
    how = {"executable_path": os.environ["NELLY_BROWSER_PATH"]} if os.getenv("NELLY_BROWSER_PATH") else \
        {"channel": os.getenv("NELLY_BROWSER_CHANNEL") or "chromium"}
    os.makedirs(profile_dir(), exist_ok=True)
    try:
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(profile_dir(), headless=False, **how)
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(url)
            print(f"Log in to {site_of(url)} in the window, then close it.")
            while context.pages:
                context.pages[0].wait_for_event("close", timeout=0)
    except Error as e:
        if type(e).__name__ != "TargetClosedError":
            print(f"the browser could not be used ({type(e).__name__}). {INSTALL}")
            return 1
    print("Saved in NELLY's browser profile.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
