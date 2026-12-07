"""Old first-word step parser, kept ONLY as the no-model fallback of action_decider."""
_STEP_ACTION = (("type ", "type"), ("write ", "type"), ("click ", "click"),
                ("press ", "press"), ("open ", "click"), ("save", "save_file"),
                ("create folder", "create_folder"), ("focus", "focus_window"))
_DELETE_WORDS = ("delete", "remove", "erase", "احذف", "امسح", "حذف", "مسح")


def action_for(step: str) -> str:
    low = (step or "").strip().lower()
    if any(w in low for w in _DELETE_WORDS):
        return "press"                       # the Delete key; Safety always asks before it runs
    for prefix, action in _STEP_ACTION:
        if low.startswith(prefix):
            return action
    return "click"


def action_params(step: str, action: str, element: dict) -> dict:
    low = (step or "").strip()
    if action == "type":
        text = low
        for p in ("type ", "write ", "enter "):
            if low.lower().startswith(p):
                text = low[len(p):].strip().strip('"\'')
                break
        return {"text": text, "bbox_norm": element["bbox_norm"]}
    if action == "press":
        if any(w in low.lower() for w in _DELETE_WORDS):
            return {"keys": ["delete"], "bbox_norm": element["bbox_norm"]}
        keys = low.split(" ", 1)[1] if " " in low else low
        return {"keys": [k.strip().lower() for k in keys.split("+")]}
    return {"bbox_norm": element["bbox_norm"]}
