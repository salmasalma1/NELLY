"""CLI opt-in tests: only mocked safety/provider state and fake input; no desktop calls."""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, ".")

from graph import safety_port
from run import _restricted_mock_live

NAMES = ("NELLY_DRY_RUN", "NELLY_LIVE_INPUT", "NELLY_ALLOW_MOCK_LIVE", "NELLY_MOCK_LIVE_PROFILE",
         "NELLY_SAFETY_MODULE", "NELLY_EXECUTOR")
previous = {name: os.environ.get(name) for name in NAMES}
try:
    for name in NAMES:
        os.environ.pop(name, None)
    clean = {name: os.environ.get(name) for name in NAMES}
    with patch("builtins.input", side_effect=["ALLOW RESTRICTED MOCK LIVE", "RUN-LIVE"]):
        with _restricted_mock_live(True):
            assert os.environ["NELLY_DRY_RUN"] == "0"
            assert os.environ["NELLY_LIVE_INPUT"] == "1"
            assert os.environ["NELLY_ALLOW_MOCK_LIVE"] == "1"
            assert os.environ["NELLY_MOCK_LIVE_PROFILE"] == "restricted_mock_live"
            assert os.environ["NELLY_EXECUTOR"] == "desktop"
            assert safety_port.safety_status()["provider"] == "mock"
            assert safety_port.safety_status()["live_safe"] is False
    assert all(os.environ.get(name) == clean[name] for name in NAMES)

    for answers in (["NO"], ["ALLOW RESTRICTED MOCK LIVE", "no"]):
        safety_port.reset()
        with patch("builtins.input", side_effect=answers):
            try:
                with _restricted_mock_live(True):
                    raise AssertionError("incorrect confirmation unexpectedly entered live mode")
            except SystemExit:
                pass
        assert all(os.environ.get(name) == clean[name] for name in NAMES)
    print("OK restricted Mock Live CLI confirmations and environment restoration")
finally:
    for name, value in previous.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    safety_port.reset()
