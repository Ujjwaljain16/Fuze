"""
core/feature_flags.py
=====================
Redis-backed feature flag service with runtime toggles, kill switches,
percentage-based rollouts, per-user targeting, and graceful env-var fallback.

Redis key schema:
    fuze:flags:{name}       → Hash: enabled (0/1), pct (0-100), description, updated_at
    fuze:flags:{name}:users → Set of explicitly targeted user IDs (optional)

Bucketing: deterministic hash(flag_name + str(user_id)) % 100 < pct
In-process cache: 5-second TTL to avoid Redis on every request.
Fallback: if Redis unavailable, returns env-var default — never raises.
"""

import os
import time
import hashlib
import threading
from typing import Optional, Dict, Any
from core.logging_config import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Env-var defaults — these are the fallback values when Redis is unavailable
# or has no record of a flag.
# ---------------------------------------------------------------------------
_ENV_DEFAULTS: Dict[str, bool] = {
    # The only flag read at runtime (blueprints/auth.py). Static settings live in UnifiedConfig.
    "cache_warm_on_login":     os.getenv("CACHE_WARM_ON_LOGIN", "false").lower() == "true",
}

# In-process cache entry: (value: bool, expires_at: float)
_LOCAL_CACHE: Dict[str, tuple] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = int(os.getenv("FEATURE_FLAGS_CACHE_TTL", "5"))

_REDIS_KEY_PREFIX = "fuze:flags:"


def _get_redis():
    """Lazy import to avoid circular dependency at module load time."""
    try:
        from utils.redis_utils import redis_cache
        if redis_cache.connected and redis_cache.redis_client:
            return redis_cache.redis_client
    except Exception:
        pass
    return None


def _bucket(flag_name: str, user_id: Optional[int]) -> int:
    """
    Deterministic user bucket [0, 99].
    Stable across restarts — based only on flag_name + user_id.
    Renaming a flag changes every user's bucket, so a percentage rollout reshuffles.
    """
    if user_id is None:
        return 0
    key = f"{flag_name}:{user_id}"
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    return int(digest, 16) % 100


def _read_from_redis(flag_name: str) -> Optional[Dict[str, Any]]:
    """Read flag hash from Redis. Returns None if Redis unavailable or key missing."""
    try:
        r = _get_redis()
        if r is None:
            return None
        redis_key = f"{_REDIS_KEY_PREFIX}{flag_name}"
        data = r.hgetall(redis_key)
        if not data:
            return None
        # Redis returns bytes; decode
        decoded = {}
        for k, v in data.items():
            k = k.decode("utf-8") if isinstance(k, bytes) else k
            v = v.decode("utf-8") if isinstance(v, bytes) else v
            decoded[k] = v
        return decoded
    except Exception as exc:
        logger.warning("feature_flag_redis_read_error", extra={"flag": flag_name, "error": str(exc)})
        return None


def is_enabled(flag_name: str, user_id: Optional[int] = None) -> bool:
    """
    Evaluate a feature flag for an optional user_id.

    Resolution order:
    1. In-process cache (5s TTL)
    2. Redis hash
    3. Env-var default

    Never raises — always returns a boolean.
    """
    # 1. In-process cache
    cache_key = f"{flag_name}:{user_id}"
    now = time.monotonic()
    
    result = None
    with _CACHE_LOCK:
        entry = _LOCAL_CACHE.get(cache_key)
        if entry is not None and entry[1] > now:
            result = entry[0]

    # Emit metric via closure to avoid import cycles / overhead blocking the return
    def _emit_metric(res: bool):
        try:
            from core.metrics import feature_flag_evaluation_total
            feature_flag_evaluation_total.labels(flag=flag_name, result=str(res).lower()).inc()
        except Exception:
            pass

    if result is not None:
        _emit_metric(result)
        return result

    # 2. Redis
    try:
        data = _read_from_redis(flag_name)
        if data is not None:
            enabled_raw = data.get("enabled", "1")
            enabled = str(enabled_raw).strip() in ("1", "true", "True")

            if not enabled:
                result = False
            else:
                pct = int(data.get("pct", "100"))
                if pct >= 100:
                    result = True
                elif pct <= 0:
                    result = False
                else:
                    # Check explicit user targeting first
                    if user_id is not None:
                        try:
                            r = _get_redis()
                            user_key = f"{_REDIS_KEY_PREFIX}{flag_name}:users"
                            if r and r.sismember(user_key, str(user_id)):
                                result = True
                            else:
                                result = _bucket(flag_name, user_id) < pct
                        except Exception:
                            result = _bucket(flag_name, user_id) < pct
                    else:
                        result = False  # Percentage flags require a user_id

            with _CACHE_LOCK:
                _LOCAL_CACHE[cache_key] = (result, now + _CACHE_TTL_SECONDS)
            _emit_metric(result)
            return result
    except Exception as exc:
        logger.warning("feature_flag_eval_error", extra={"flag": flag_name, "error": str(exc)})

    # 3. Env-var fallback
    result = _ENV_DEFAULTS.get(flag_name, False)
    with _CACHE_LOCK:
        _LOCAL_CACHE[cache_key] = (result, now + _CACHE_TTL_SECONDS)
    _emit_metric(result)
    return result
