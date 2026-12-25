"""Reading JSON request bodies without trusting their shape."""
from flask import request

from core.http_errors import error_response


def json_object() -> dict:
    """The JSON object in the request body, or {} when the body is missing, malformed or not an object."""
    data = request.get_json(silent=True)
    return _without_nul(data) if isinstance(data, dict) else {}


def _without_nul(value):
    """Postgres can't store the NUL character in text, so a pasted one made the whole save fail."""
    if isinstance(value, str):
        return value.replace('\x00', '')
    if isinstance(value, list):
        return [_without_nul(item) for item in value]
    if isinstance(value, dict):
        return {key: _without_nul(item) for key, item in value.items()}
    return value


def not_text_error(data: dict, *fields: str):
    """The 400 response for the first of `fields` that is present and not a string, or None."""
    for field in fields:
        if not isinstance(data.get(field), (str, type(None))):
            return error_response('invalid_input', f'{field} must be text', 400)
    return None
