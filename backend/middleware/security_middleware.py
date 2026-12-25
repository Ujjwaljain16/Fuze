"""
User Authorization & Input Security Middleware
Implements user data isolation checks, input validation, and security headers:
- Validates user ownership of resources
- Ensures request data is sanitized and stored on Flask g.validated_data
- Adds modern HTTP security headers (HSTS, CSP, COOP, CORP, Nosniff)
"""

from urllib.parse import urlsplit
from functools import wraps
from typing import Tuple, Dict, Any, Optional, List
from flask import request, g
from core.http_errors import error_response
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from flask_jwt_extended.exceptions import JWTExtendedException
from core.logging_config import get_logger

logger = get_logger(__name__)

# ============================================================================
# USER DATA ISOLATION & AUTHORIZATION
# ============================================================================

def get_current_user_id() -> int:
    """
    Get authenticated user ID from JWT token.
    Raises ValueError if missing or invalid.
    """
    try:
        verify_jwt_in_request()
        user_id = get_jwt_identity()

        if user_id is None:
            raise ValueError("Invalid token: user ID not found")

        if isinstance(user_id, dict):
            user_id = user_id.get('id') or user_id.get('user_id')

        if user_id is None:
            raise ValueError("Invalid token payload structure")

        return int(user_id)
    except JWTExtendedException as jwt_err:
        raise ValueError(f"Authentication failed: {str(jwt_err)}")
    except (TypeError, ValueError) as err:
        raise ValueError(f"Invalid user identity: {str(err)}")


def validate_user_owns_resource(user_id: int, resource_user_id: int) -> bool:
    """
    Validate that the authenticated user owns the resource.
    """
    if user_id != resource_user_id:
        logger.warning("security_resource_ownership_denied", extra={"user_id": user_id, "resource_owner_id": resource_user_id})
        return False
    return True


# ============================================================================
# INPUT SANITIZATION AND VALIDATION
# ============================================================================

LARGE_TEXT_FIELDS = {'extracted_text', 'content', 'description', 'notes', 'body', 'text'}


def is_web_url(url: Any) -> bool:
    """An absolute http(s) address, with no control characters a browser would drop before reading the scheme."""
    if not isinstance(url, str) or any(ord(c) < 32 for c in url):
        return False
    try:
        parts = urlsplit(url.strip())
        return parts.scheme.lower() in ('http', 'https') and bool(parts.hostname)
    except ValueError:
        return False


def validate_input(data: Any, field_rules: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Bound the length of every string in a payload.

    Text is not searched for SQL or HTML: queries are parameterized and React escapes output, so a
    pattern match stops no attack and only rejects bookmarks about SQL or JavaScript.
    """
    if isinstance(data, list):
        items = [(None, item) for item in data]
    elif isinstance(data, dict):
        items = list(data.items())
    else:
        return True, ""

    for key, value in items:
        if isinstance(value, str):
            limit = (field_rules or {}).get(key, {}).get('max_string_length', 10000)
            if limit is not None and key not in LARGE_TEXT_FIELDS and len(value) > limit:
                return False, f"Field {key} exceeds maximum length"
        elif isinstance(value, (dict, list)):
            is_valid, error = validate_input(value, field_rules)
            if not is_valid:
                return False, error
    return True, ""


def sanitize_string(value: str) -> str:
    """Sanitize string input by stripping null bytes and leading/trailing whitespace."""
    if value is None:
        return ''  # JSON null used to become the literal title/notes "None"
    if not isinstance(value, str):
        return str(value)
    return value.replace('\x00', '').strip()


# ============================================================================
# REQUEST VALIDATION MIDDLEWARE
# ============================================================================

def validate_request_data(required_fields: Optional[List[str]] = None, field_rules: Optional[Dict[str, Any]] = None):
    """
    Decorator to validate JSON request payloads and store sanitized result in Flask g.validated_data.
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if request.method in ['POST', 'PUT', 'PATCH']:
                data = request.get_json(silent=True) or {}

                if required_fields:
                    missing_fields = [field for field in required_fields if field not in data or data[field] is None]
                    if missing_fields:
                        return error_response('missing_fields', 'Missing required fields', 400,
                                              missing_fields=missing_fields)

                is_valid, error = validate_input(data, field_rules=field_rules)
                if not is_valid:
                    return error_response('invalid_input', error, 400)

                large_text_fields = {'extracted_text', 'content', 'description', 'notes', 'body', 'text'}
                sanitized_data = {}
                for key, value in data.items():
                    if isinstance(value, str):
                        if key in large_text_fields:
                            sanitized_data[key] = value.replace('\x00', '')
                        else:
                            sanitized_data[key] = sanitize_string(value)
                    else:
                        sanitized_data[key] = value

                g.validated_data = sanitized_data

            return func(*args, **kwargs)

        return wrapper
    return decorator


def add_security_headers(response):
    """Add modern security headers to HTTP response."""
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    response.headers['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
    response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
    response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
    # The API only serves JSON and event streams: nothing it returns should ever load or run anything.
    response.headers['Content-Security-Policy'] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response
