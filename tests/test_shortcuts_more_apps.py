"""Shortcut tables for chat, Office, media and accessibility apps: the planner's spelling maps through the app
catalog, sending keys carry a risk note, and no listed shortcut is a banned combination. No model, no screen."""
import sys
sys.path.insert(0, ".")
from knowledge.shortcuts import APPS, shortcuts_for, is_banned, app_key   # noqa: E402

assert app_key("Discord") == "discord" and app_key("discord.exe") == "discord"
assert app_key("Microsoft Word") == "office" and app_key("Google Chrome") == "browser"
assert app_key("MS Excel") == "excel"
d = shortcuts_for("Discord")
assert "ctrl+k: quick switcher" in d and "enter: send the message in the message box [sends" in d, d
x = shortcuts_for("Excel")
assert "ctrl+g: Go To" in x and "ctrl+s: save" in x, x                    # its own list + the Office list
assert "Never press:" in shortcuts_for("Spotify") and "space: play or pause" in shortcuts_for("Spotify")
for app in ("whatsapp", "telegram", "teams", "discord"):
    sends = [w for k, w, r in APPS[app] if k == ("enter",)]
    assert sends and all("send" in w for w in sends), app
    assert all("sends" in r for k, w, r in APPS[app] if k == ("enter",)), app
for app, items in APPS.items():
    for keys, _, _ in items:
        assert not is_banned(keys), (app, keys)
print("ok")
