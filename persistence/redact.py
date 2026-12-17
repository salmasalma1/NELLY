
"""
Privacy redaction before persistence.

Rules:
1. Never persist raw user goals, prompts, questions, or answers.
2. Mask credentials and secret-looking values.
3. Never persist typed text, form values, or clipboard contents.
4. Remove screen-readable content and image data.
5. Preserve safe structural element metadata.
6. Avoid serializing arbitrary objects.
7. Return a new JSON-safe structure without mutating the original state.
"""

import re


MASK = "[REDACTED]"
OMIT = "[OMITTED]"

_SECRET_KEY = re.compile(
    r"pass(word|wd)?|secret|token|api[_-]?key|authorization|cookie|credential",
    re.I,
)

_SECRET_VAL = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|Bearer\s+[A-Za-z0-9._\-]{8,})",
    re.I,
)

_MAX_DEPTH = 12


def _normalize_key(key):
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


_PRIVATE_TEXT_KEYS = {
    _normalize_key(key)
    for key in {
        "goal", "raw_goal", "user_goal",
        "prompt", "user_prompt",
        "question", "answer", "user_answer",
        "user_message", "message_text",
    }
}

_ALWAYS_PRIVATE_KEYS = {
    _normalize_key(key)
    for key in {
        "typed_text", "entered_text", "input_text",
        "typed_value", "text_value", "field_value",
        "clipboard_text", "clipboard_content",
        "form_data", "form_values", "form_fields",
        "user_input", "input_value",
    }
}

_SCREEN_TEXT_KEYS = {
    _normalize_key(key)
    for key in {
        "found_text", "screen_text", "page_text",
        "ocr_text", "visible_text", "accessible_text",
        "inner_text", "window_title", "page_title",
        "document_title",
    }
}

_IMAGE_KEYS = {
    _normalize_key(key)
    for key in {
        "image", "image_bytes", "screenshot",
        "screenshot_bytes", "screen_image",
        "frame", "frame_bytes",
    }
}

_SENSITIVE_CONTAINERS = {
    _normalize_key(key)
    for key in {
        "parameters", "form", "form_data",
        "form_values", "form_fields",
        "input_data", "inputs", "clipboard",
    }
}

_SENSITIVE_CONTAINER_VALUE_KEYS = {
    _normalize_key(key)
    for key in {
        "text", "value", "input", "content",
        "data", "email", "phone", "address",
        "username", "message",
    }
}

_ERROR_TEXT_KEYS = {
    _normalize_key(key)
    for key in {
        "error", "error_message", "exception",
        "exception_message", "traceback",
        "stderr", "stdout", "failure_reason",
    }
}

_KEEP_ELEMENT = (
    "id",
    "element_id",
    "stable_id",
    "type",
    "kind",
    "bbox_norm",
    "confidence",
    "clickable",
    "editable",
    "disabled",
    "source",
)


def _redact_elements(elements):
    """Keep structural element metadata, never visible element text."""
    cleaned = []

    for element in elements:
        if not isinstance(element, dict):
            continue

        item = {
            key: _walk(value, depth=1, key=key)
            for key, value in element.items()
            if key in _KEEP_ELEMENT
        }

        if "text" in element:
            item["text"] = MASK

        if "description" in element:
            item["description"] = MASK

        cleaned.append(item)

    return cleaned


def _walk(value, depth=0, key=None, sensitive_context=False):
    if depth > _MAX_DEPTH:
        return OMIT

    normalized_key = _normalize_key(key) if key is not None else ""

    if isinstance(key, str):
        if _SECRET_KEY.search(key):
            return MASK

        if normalized_key in _PRIVATE_TEXT_KEYS:
            return MASK

        if normalized_key in _ALWAYS_PRIVATE_KEYS:
            return MASK

        if normalized_key in _SCREEN_TEXT_KEYS:
            return MASK if value else value

        if normalized_key in _IMAGE_KEYS:
            return OMIT

        if normalized_key in _ERROR_TEXT_KEYS:
            if normalized_key in {"traceback", "stderr", "stdout"}:
                return OMIT
            return MASK

        if normalized_key in {"elements", "allelements"}:
            if isinstance(value, list):
                return _redact_elements(value)

        # Only mask a sensitive field directly when it contains a scalar.
        # If it contains a dict/list, recurse so its structure is preserved
        # and the nested values can be redacted individually.
        if (
            sensitive_context
            and normalized_key in _SENSITIVE_CONTAINER_VALUE_KEYS
            and not isinstance(value, (dict, list, tuple))
        ):
            return MASK

    child_sensitive_context = (
        sensitive_context
        or normalized_key in _SENSITIVE_CONTAINERS
    )

    if isinstance(value, dict):
        output = {}

        for child_key, child_value in value.items():
            output[child_key] = _walk(
                child_value,
                depth + 1,
                child_key,
                child_sensitive_context,
            )

        execution = value.get("execution") or {}

        if (
            isinstance(execution, dict)
            and str(execution.get("action_type", "")).lower() == "type"
            and isinstance(value.get("step"), str)
        ):
            output["step"] = (
                f"type [{len(value['step'])} chars redacted]"
            )

        return output

    if isinstance(value, (list, tuple)):
        return [
            _walk(
                item,
                depth + 1,
                sensitive_context=child_sensitive_context,
            )
            for item in value
        ]

    if isinstance(value, str):
        return _SECRET_VAL.sub(MASK, value)

    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, (bytes, bytearray, memoryview)):
        return OMIT

    # Do not serialize arbitrary object representations.
    return OMIT


def redact(state: dict) -> dict:
    """Return a privacy-filtered copy of the supplied state."""
    if not isinstance(state, dict):
        raise TypeError("redact() expects a dictionary")

    return _walk(state)
