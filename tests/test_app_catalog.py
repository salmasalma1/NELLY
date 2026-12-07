"""App catalog: many apps can be opened by name with fixed launch methods; shells and system tools never; the
target guard and both executors know the catalog's process names. Fakes only (no program is started)."""
import os
import sys
sys.path.insert(0, ".")
os.environ.pop("NELLY_LIVE_INPUT", None)
from knowledge import apps as A                                     # noqa: E402

assert len(A.APPS) >= 30
for name, key in (("Google Chrome", "chrome"), ("Microsoft Word", "word"), ("discord", "discord"),
                  ("WhatsApp Desktop", "whatsapp"), ("osk", "on-screen keyboard"), ("Spotify.exe", "spotify"),
                  ("This PC", "file explorer"), ("  ms   paint ", "paint")):
    assert A.app_key(name) == key, (name, A.app_key(name))
for bad in ("cmd", "PowerShell", "Windows Terminal", "regedit", "Task Manager", "Control Panel", "VS Code",
            "run dialog", "", None, "notepad; calc", "C:\\x.exe"):
    assert A.app_key(bad) is None and A.launch_plan(bad) == [], bad
assert "discord.exe" in A.processes("Discord") and A.processes("unknown") == frozenset()
for key, info in A.APPS.items():                                     # every entry is well formed
    assert info["processes"] and info["launch"], key
    assert all(p == p.lower() and p.endswith(".exe") for p in info["processes"]), key
    assert all(item[0] in ("exe", "start", "uri", "path") for item in info["launch"]), key

# launch: fixed values only, first method that works wins; unregistered protocol is never opened
started = []
import subprocess, shutil                                           # noqa: E401,E402
subprocess.Popen = lambda cmd, *a, **k: started.append(("popen", cmd))
os.startfile = lambda v: started.append(("startfile", v))           # not on Linux: injected
shutil.which = lambda n, *a, **k: n if n == "mspaint.exe" else None
A._uri_registered = lambda uri: uri == "spotify:"
A._app_path_registered = lambda exe: exe == "chrome.exe"
assert A.launch("paint") == (True, "exe:mspaint.exe") and started[-1] == ("popen", ["mspaint.exe"])
assert A.launch("spotify")[0] and started[-1] == ("startfile", "spotify:")
assert A.launch("chrome")[0] and started[-1] == ("startfile", "chrome.exe")
n = len(started)
os.environ["LOCALAPPDATA"] = os.path.join(os.sep, "no_such_dir_nelly")   # Discord may really be installed here
ok, why = A.launch("discord")                                      # protocol not registered, no install folder
assert not ok and "uri: FileNotFoundError" in why and len(started) == n
assert A.launch("cmd") == (False, "'cmd' is not in the app catalog")

# the target guard and both executors use it
from vision.target_guard import app_processes                       # noqa: E402
assert app_processes("Discord") == {"discord"} and app_processes("notepad") == {"notepad"}
from execution.desktop import apps as DA                            # noqa: E402
assert DA.app_key("Microsoft Word") == "word" and "winword.exe" in DA.processes_for("word")
assert DA.app_key("cmd") is None
from execution import desktop_adapter as X                          # noqa: E402
os.environ["NELLY_DRY_RUN"] = "1"
r = X.execute({"action_id": "a", "task_id": "t", "action_type": "open_app", "parameters": {"app": "Discord"}})
assert r["status"] == "success" and r["output"]["dry_run"] and r["output"]["would_open"] == "discord", r
r = X.execute({"action_id": "a", "task_id": "t", "action_type": "open_app", "parameters": {"app": "powershell"}})
assert r["status"] == "failed" and r["output"]["reject_code"] == "app_not_allowed", r
print("test_app_catalog OK")
