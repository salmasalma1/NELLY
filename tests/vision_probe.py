"""Safe availability probe for the vision package imports, including tests that deliberately block them."""
import importlib.util


def available() -> bool:
    try:
        return bool(importlib.util.find_spec("contracts") and importlib.util.find_spec("nelly_vision"))
    except (ImportError, ModuleNotFoundError, ValueError):
        return False
