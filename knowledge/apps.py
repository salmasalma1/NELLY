"""
Application catalog: the programs NELLY may open, the process names of their windows, and the names people use.

One table, read by:
  * execution/desktop_adapter.py     open_app (interim executor) and focus_window
  * execution/desktop/apps.py         the desktop executor's launch and process tables
  * vision/target_guard.py            "is this window really the app?" (process names)

How an app is started (tried in order, first one that works wins). Every value is fixed here: nothing the model
writes is ever executed, there is no shell and no argument from the model.
  ("exe", "mspaint.exe")                          a program on the PATH (Windows' own tools)
  ("start", "chrome.exe")                         ShellExecute by name: uses the "App Paths" registry (installed apps)
  ("uri", "discord:")                             a protocol the app registered (Store apps, Discord, Spotify...)
  ("path", "%LOCALAPPDATA%\\Discord\\Update.exe", ["--processStart", "Discord.exe"])
                                                  a per-user install; environment variables are expanded

Deliberately NOT here (the agent must never start them): terminals and shells (cmd, PowerShell, Windows Terminal,
WSL), code editors, the registry editor, Task Manager, Control Panel, services, password managers. Opening
Settings is allowed; every change inside it is still decided by the safety gate.
To add an app: one entry below (key, aliases, processes, launch). Process names are lower case, with .exe.
"""
from typing import Dict, List, Optional, Tuple

Launch = Tuple  # ("exe"|"start"|"uri", value) or ("path", value, [args])

APPS: Dict[str, dict] = {
    # --- Windows ---------------------------------------------------------------------------------------------
    "notepad": {"aliases": ["notepad.exe", "windows notepad"], "processes": ["notepad.exe"],
                "launch": [("exe", "notepad.exe")]},
    "file explorer": {"aliases": ["explorer", "explorer.exe", "windows explorer", "files", "my computer", "this pc"],
                      "processes": ["explorer.exe"], "launch": [("exe", "explorer.exe")]},
    "calculator": {"aliases": ["calc", "calc.exe", "windows calculator"],
                   "processes": ["calculatorapp.exe", "calculator.exe"], "launch": [("exe", "calc.exe")]},
    "paint": {"aliases": ["mspaint", "mspaint.exe", "ms paint", "microsoft paint"], "processes": ["mspaint.exe"],
              "launch": [("exe", "mspaint.exe"), ("uri", "ms-paint:")]},
    "wordpad": {"aliases": ["write", "write.exe", "wordpad.exe"], "processes": ["wordpad.exe"],
                "launch": [("exe", "write.exe")]},
    "snipping tool": {"aliases": ["snip", "snipping", "screen snip", "snippingtool.exe"],
                      "processes": ["snippingtool.exe", "screenclippinghost.exe"],
                      "launch": [("uri", "ms-screenclip:"), ("exe", "snippingtool.exe")]},
    "settings": {"aliases": ["windows settings", "pc settings"], "processes": ["systemsettings.exe"],
                 "launch": [("uri", "ms-settings:")]},
    "photos": {"aliases": ["windows photos", "microsoft photos"], "processes": ["photos.exe", "microsoft.photos.exe"],
               "launch": [("uri", "ms-photos:")]},
    "camera": {"aliases": ["windows camera"], "processes": ["windowscamera.exe"],
               "launch": [("uri", "microsoft.windows.camera:")]},
    "clock": {"aliases": ["alarms", "alarms & clock", "timer", "stopwatch"], "processes": ["time.exe"],
              "launch": [("uri", "ms-clock:")]},
    "media player": {"aliases": ["windows media player", "groove", "music"],
                     "processes": ["microsoft.media.player.exe", "wmplayer.exe"],
                     "launch": [("uri", "mswindowsmusic:"), ("start", "wmplayer.exe")]},
    "microsoft store": {"aliases": ["store", "windows store"], "processes": ["winstore.app.exe"],
                        "launch": [("uri", "ms-windows-store:")]},
    # accessibility tools (users with motor or visual impairments)
    "magnifier": {"aliases": ["magnify", "magnify.exe", "screen magnifier"], "processes": ["magnify.exe"],
                  "launch": [("exe", "magnify.exe")]},
    "on-screen keyboard": {"aliases": ["osk", "osk.exe", "onscreen keyboard", "screen keyboard"],
                           "processes": ["osk.exe"], "launch": [("exe", "osk.exe")]},
    "narrator": {"aliases": ["narrator.exe", "screen reader"], "processes": ["narrator.exe"],
                 "launch": [("exe", "narrator.exe")]},
    # --- browsers ----------------------------------------------------------------------------------------------
    "chrome": {"aliases": ["google chrome", "chrome.exe"], "processes": ["chrome.exe"],
               "launch": [("start", "chrome.exe")]},
    "edge": {"aliases": ["microsoft edge", "msedge", "msedge.exe"], "processes": ["msedge.exe"],
             "launch": [("start", "msedge.exe"), ("uri", "microsoft-edge:")]},
    "firefox": {"aliases": ["mozilla firefox", "firefox.exe"], "processes": ["firefox.exe"],
                "launch": [("start", "firefox.exe")]},
    "brave": {"aliases": ["brave browser", "brave.exe"], "processes": ["brave.exe"],
              "launch": [("start", "brave.exe")]},
    # --- Office --------------------------------------------------------------------------------------------------
    "word": {"aliases": ["microsoft word", "winword", "winword.exe", "ms word"], "processes": ["winword.exe"],
             "launch": [("start", "winword.exe")]},
    "excel": {"aliases": ["microsoft excel", "excel.exe", "ms excel"], "processes": ["excel.exe"],
              "launch": [("start", "excel.exe")]},
    "powerpoint": {"aliases": ["microsoft powerpoint", "powerpnt", "powerpnt.exe", "ms powerpoint"],
                   "processes": ["powerpnt.exe"], "launch": [("start", "powerpnt.exe")]},
    "outlook": {"aliases": ["microsoft outlook", "outlook.exe", "mail"], "processes": ["outlook.exe", "olk.exe"],
                "launch": [("start", "outlook.exe"), ("uri", "outlookmail:")]},
    "onenote": {"aliases": ["microsoft onenote", "onenote.exe"], "processes": ["onenote.exe"],
                "launch": [("start", "onenote.exe"), ("uri", "onenote:")]},
    "acrobat reader": {"aliases": ["adobe reader", "acrobat", "adobe acrobat", "pdf reader"],
                       "processes": ["acrord32.exe", "acrobat.exe"],
                       "launch": [("start", "acrobat.exe"), ("start", "acrord32.exe")]},
    # --- communication -----------------------------------------------------------------------------------------
    "discord": {"aliases": ["discord.exe"], "processes": ["discord.exe"],
                "launch": [("uri", "discord:"),
                           ("path", "%LOCALAPPDATA%\\Discord\\Update.exe", ["--processStart", "Discord.exe"])]},
    "whatsapp": {"aliases": ["whatsapp desktop", "whatsapp.exe"], "processes": ["whatsapp.exe", "whatsapp.root.exe"],
                 "launch": [("uri", "whatsapp:")]},
    "telegram": {"aliases": ["telegram desktop", "telegram.exe"], "processes": ["telegram.exe"],
                 "launch": [("uri", "tg:"), ("path", "%APPDATA%\\Telegram Desktop\\Telegram.exe", [])]},
    "teams": {"aliases": ["microsoft teams", "ms teams", "ms-teams.exe"], "processes": ["ms-teams.exe", "teams.exe"],
              "launch": [("uri", "msteams:"), ("start", "ms-teams.exe")]},
    "zoom": {"aliases": ["zoom meetings", "zoom.exe"], "processes": ["zoom.exe"],
             "launch": [("path", "%APPDATA%\\Zoom\\bin\\Zoom.exe", []), ("uri", "zoommtg:")]},
    # --- media ----------------------------------------------------------------------------------------------------
    "spotify": {"aliases": ["spotify.exe"], "processes": ["spotify.exe"],
                "launch": [("uri", "spotify:"), ("path", "%APPDATA%\\Spotify\\Spotify.exe", [])]},
    "vlc": {"aliases": ["vlc media player", "vlc.exe"], "processes": ["vlc.exe"], "launch": [("start", "vlc.exe")]},
}

# Never startable and never treated as an app to drive, whatever a model asks for.
FORBIDDEN = frozenset({
    "cmd", "cmd.exe", "command prompt", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "windows terminal",
    "terminal", "wt", "wt.exe", "wsl", "bash", "regedit", "registry editor", "task manager", "taskmgr",
    "control panel", "services", "mmc", "code", "vs code", "visual studio code", "run", "run dialog",
})

_INDEX: Dict[str, str] = {}
for _key, _info in APPS.items():
    _INDEX[_key] = _key
    for _a in _info["aliases"]:
        _INDEX[_a.lower()] = _key


def app_key(name: Optional[str]) -> Optional[str]:
    """Catalog key for a name a planner or a user may use ("Google Chrome" -> "chrome"); None when unknown or
    forbidden."""
    n = " ".join(str(name or "").strip().lower().split())
    if not n or n in FORBIDDEN:
        return None
    if n in _INDEX:
        return _INDEX[n]
    if n.endswith(".exe") and n[:-4] in _INDEX:
        return _INDEX[n[:-4]]
    return None


def processes(name: Optional[str]) -> frozenset:
    """Process names (lower case, with .exe) of the app's windows; empty when unknown."""
    key = app_key(name)
    return frozenset(APPS[key]["processes"]) if key else frozenset()


def launch_plan(name: Optional[str]) -> List[Launch]:
    """The ways to start the app, in order; [] when it is unknown or forbidden."""
    key = app_key(name)
    return list(APPS[key]["launch"]) if key else []


def openable() -> List[str]:
    return sorted(APPS)


def _uri_registered(uri: str) -> bool:
    """A protocol handler exists for this scheme (HKEY_CLASSES_ROOT\\<scheme> with "URL Protocol"). Checked first,
    because opening an unregistered scheme makes Windows show a "get an app" pop-up instead of failing."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, uri.rstrip(":").split(":")[0]) as k:
            winreg.QueryValueEx(k, "URL Protocol")
        return True
    except Exception:                                        # noqa: BLE001  (not Windows, or not registered)
        return False


def _app_path_registered(exe: str) -> bool:
    """The app is registered under App Paths (HKCU or HKLM), so ShellExecute can start it by name."""
    try:
        import winreg
        sub = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, sub):
                    return True
            except OSError:
                continue
    except Exception:                                        # noqa: BLE001
        pass
    return False


def launch(name: str) -> Tuple[bool, str]:
    """Start the app (Windows). -> (True, how) on the first launch method that works, (False, why) otherwise.
    Fixed values only: no shell, no model text."""
    import os
    plan = launch_plan(name)
    if not plan:
        return False, f"{name!r} is not in the app catalog"
    errors = []
    for item in plan:
        kind, value = item[0], item[1]
        try:
            if kind == "exe":
                import shutil
                import subprocess
                if not shutil.which(value):
                    raise FileNotFoundError(value)
                subprocess.Popen([value])
            elif kind == "start":
                if not _app_path_registered(value):
                    raise FileNotFoundError(value)
                os.startfile(value)                          # ShellExecute through the App Paths registry
            elif kind == "uri":
                if not _uri_registered(value):
                    raise FileNotFoundError(value)
                os.startfile(value)                          # the app's own protocol handler
            elif kind == "path":
                path = os.path.expandvars(value)
                if not os.path.isfile(path):
                    raise FileNotFoundError(os.path.basename(path))
                import subprocess
                subprocess.Popen([path] + list(item[2] if len(item) > 2 else []))
            else:
                continue
            return True, f"{kind}:{os.path.basename(str(value))}"
        except Exception as e:                               # noqa: BLE001  (try the next way)
            errors.append(f"{kind}: {type(e).__name__}")
    return False, "could not start it (" + "; ".join(errors) + ")"
