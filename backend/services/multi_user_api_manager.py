#!/usr/bin/env python3
"""
Multi-User API Key Management System
Manages API keys for multiple users with distributed Redis rate limiting,
secure Fernet encryption, and UTC timezone tracking.
"""

import os
import sys
import hashlib
import base64
import threading
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional
from dataclasses import dataclass, field
from enum import Enum
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from dotenv import load_dotenv

from core.logging_config import get_logger
from utils.redis_utils import redis_cache

logger = get_logger("MultiUserAPIManager")

load_dotenv()

# Add backend directory to path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from models import db, User
from utils.timefmt import iso_utc



KEY_CACHE_SECONDS = 60
SYSTEM_KEY_DAILY_LIMIT = int(os.environ.get('SYSTEM_GEMINI_DAILY_LIMIT_PER_USER', '30'))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _system_key_uses_key(user_id: int) -> str:
    """Redis counter of today's uses of the shared system key by one user."""
    return f"fuze:system_key_uses:{user_id}:{_now():%Y%m%d}"


def _quota_windows(user_id: int, now: Optional[datetime] = None):
    """(key, ttl) for the minute, day and month windows that `now` falls in."""
    now = now or _now()
    return (
        (f"fuze:rate:{user_id}:minute:{now:%Y%m%d%H%M}", 120),
        (f"fuze:rate:{user_id}:day:{now:%Y%m%d}", 2 * 86400),
        (f"fuze:rate:{user_id}:month:{now:%Y%m}", 32 * 86400),
    )

class APIKeyStatus(str, Enum):
    ACTIVE = "active"
    RATE_LIMITED = "rate_limited"
    EXPIRED = "expired"
    INVALID = "invalid"
    QUOTA_EXCEEDED = "quota_exceeded"
    REVOKED = "revoked"


@dataclass
class UserAPIKey:
    user_id: int
    api_key_hash: str
    api_key_name: str
    status: APIKeyStatus
    encrypted_key: Optional[str] = None
    daily_requests: int = 0
    monthly_requests: int = 0
    last_used: Optional[datetime] = field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: Optional[datetime] = None
    cached_at: float = field(default_factory=time.monotonic)


def _hkdf(key_material: str) -> bytes:
    """32-byte Fernet key for stored API keys, derived with a purpose-specific info string."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"fuze-api-key-encryption-v1",
    ).derive(key_material.encode('utf-8'))


class MultiUserAPIManager:
    """Manages multi-tenant API keys with distributed Redis rate limiting and thread safety."""

    def __init__(self, redis_client=None):
        self.user_api_keys: Dict[int, UserAPIKey] = {}
        self.rate_limit_cache: Dict[int, Dict] = {}
        self.uses_without_redis: Dict[str, int] = {}
        self.lock = threading.RLock()
        self.redis = redis_client or redis_cache

        self.REQUESTS_PER_MINUTE = 15
        self.REQUESTS_PER_DAY = 1500
        self.REQUESTS_PER_MONTH = 45000

        secret_key = os.environ.get('SECRET_KEY') or os.environ.get('ENCRYPTION_SECRET')
        if not secret_key:
            from core.app_env import is_production
            if is_production():
                raise RuntimeError("SECRET_KEY environment variable required in production")
            logger.warning("SECRET_KEY missing, using development fallback key")
            secret_key = "development-fallback-secret-key-do-not-use-in-prod"

        # SECRET_KEY-derived keys. HKDF with a fixed, purpose-specific `info` string keeps this
        # key independent of other uses of SECRET_KEY (e.g. Flask session signing). The legacy
        # plain-SHA256 derivation is read-only: values encrypted before HKDF keep decrypting.
        secret_hkdf = Fernet(base64.urlsafe_b64encode(_hkdf(secret_key)))
        secret_legacy = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode('utf-8')).digest()))

        # API_KEY_ENCRYPTION_KEY (optional) decouples stored keys from SECRET_KEY, so SECRET_KEY can
        # be rotated without locking users out of their Gemini keys. When set it encrypts all new
        # values; the SECRET_KEY-derived keys are only read, for values written before it was set.
        encryption_key = os.environ.get('API_KEY_ENCRYPTION_KEY', '').strip()
        if encryption_key:
            self.cipher = Fernet(base64.urlsafe_b64encode(_hkdf(encryption_key)))
            self._fallback_ciphers = (secret_hkdf, secret_legacy)
        else:
            self.cipher = secret_hkdf
            self._fallback_ciphers = (secret_legacy,)

    def encrypt_api_key(self, api_key: str) -> str:
        """Encrypt API key using Fernet symmetric encryption (current key)."""
        return self.cipher.encrypt(api_key.encode('utf-8')).decode('utf-8')

    def decrypt_api_key(self, encrypted_key: str) -> Optional[str]:
        """Decrypt API key safely without logging secret material."""
        decrypted, _ = self._decrypt_with_source(encrypted_key)
        return decrypted

    def _decrypt_with_source(self, encrypted_key: str) -> "tuple[Optional[str], bool]":
        """Decrypt, trying the current key first, then the older ones (newest first).

        Returns (decrypted_value, used_legacy_key): used_legacy_key is True when an older key
        decrypted it, so callers with DB write access can re-encrypt onto the current key on read.
        """
        token = encrypted_key.encode('utf-8')
        for index, cipher in enumerate((self.cipher, *self._fallback_ciphers)):
            try:
                return cipher.decrypt(token).decode('utf-8'), index > 0
            except InvalidToken:
                continue
            except Exception:
                break
        logger.error("api_key_decryption_failed")
        return None, False

    def _reencrypt_stored_key(self, user: User, plaintext: str) -> str:
        """Replace the user's stored ciphertext with one under the current key (caller commits)."""
        from sqlalchemy.orm.attributes import flag_modified
        encrypted = self.encrypt_api_key(plaintext)
        metadata = dict(user.user_metadata) if user.user_metadata else {}
        key_meta = dict(metadata.get('api_key', {}))
        key_meta['encrypted'] = encrypted
        metadata['api_key'] = key_meta
        user.user_metadata = metadata
        flag_modified(user, 'user_metadata')
        return encrypted

    def reencrypt_all_stored_keys(self) -> Dict[str, int]:
        """Move every stored key onto the current key now instead of waiting for it to be used.

        Run after setting API_KEY_ENCRYPTION_KEY and before rotating SECRET_KEY
        (scripts/reencrypt_api_keys.py). Returns counts: current, reencrypted, undecryptable.
        """
        counts = {'current': 0, 'reencrypted': 0, 'undecryptable': 0}
        for user in db.session.query(User).filter(User.user_metadata.isnot(None)):
            encrypted = ((user.user_metadata or {}).get('api_key') or {}).get('encrypted')
            if not encrypted:
                continue
            plaintext, used_older_key = self._decrypt_with_source(encrypted)
            if plaintext is None:
                counts['undecryptable'] += 1
            elif used_older_key:
                self._reencrypt_stored_key(user, plaintext)
                counts['reencrypted'] += 1
            else:
                counts['current'] += 1
        db.session.commit()
        with self.lock:
            self.user_api_keys.clear()  # cached entries may hold the old ciphertext
        return counts

    def hash_api_key(self, api_key: str) -> str:
        """One-way SHA256 hash for API key validation."""
        return hashlib.sha256(api_key.encode('utf-8')).hexdigest()

    def validate_api_key(self, api_key: str) -> bool:
        """Validate Gemini API key format."""
        if not api_key or not isinstance(api_key, str):
            return False
        clean_key = api_key.strip()
        if len(clean_key) < 25:
            return False
        return True

    def add_user_api_key(self, user_id: int, api_key: str, api_key_name: Optional[str] = None) -> bool:
        """Add or update a user's API key."""
        try:
            if not self.validate_api_key(api_key):
                logger.error("api_key_invalid_format", extra={"user_id": user_id})
                return False

            clean_key = api_key.strip()

            try:
                from services.api_key_revocation_manager import get_revocation_manager
                revocation_manager = get_revocation_manager()
                revocation_manager.remove_from_revocation_list(clean_key)
            except Exception as e:
                logger.warning("api_key_revocation_clear_failed", extra={"error": str(e)})

            encrypted_key = self.encrypt_api_key(clean_key)
            api_key_hash = self.hash_api_key(clean_key)
            now = datetime.now(timezone.utc)

            user_api_key = UserAPIKey(
                user_id=user_id,
                api_key_hash=api_key_hash,
                api_key_name=api_key_name or f"API Key {now.strftime('%Y-%m-%d')}",
                status=APIKeyStatus.ACTIVE,
                encrypted_key=encrypted_key,
                created_at=now,
                last_used=now
            )

            self.save_user_api_key_to_db(user_api_key, encrypted_key)
            self._cache_key(user_api_key)
            logger.info("api_key_added_successfully", extra={"user_id": user_id})
            return True

        except Exception as e:
            logger.error("api_key_add_failed", extra={"user_id": user_id, "error": str(e)})
            return False

    def _cache_key(self, user_api_key: UserAPIKey) -> None:
        with self.lock:
            user_api_key.cached_at = time.monotonic()
            self.user_api_keys[user_api_key.user_id] = user_api_key

    def _cached_key(self, user_id: int) -> Optional[UserAPIKey]:
        """The key cached in this process, unless it is old: another process may have replaced it since."""
        with self.lock:
            cached = self.user_api_keys.get(user_id)
            if cached is not None and time.monotonic() - cached.cached_at > KEY_CACHE_SECONDS:
                del self.user_api_keys[user_id]
                return None
            return cached

    def forget_cached_key(self, user_id: int) -> None:
        with self.lock:
            self.user_api_keys.pop(user_id, None)

    def _own_key(self, user_id: int) -> "tuple[Optional[str], bool]":
        """The key this user saved, decrypted, and whether it has been revoked."""
        from services.api_key_revocation_manager import get_revocation_manager
        revocation_manager = get_revocation_manager()

        # 1. Check in-memory cache
        user_api_key = self._cached_key(user_id)

        if user_api_key and user_api_key.status == APIKeyStatus.ACTIVE and user_api_key.encrypted_key:
            decrypted = self.decrypt_api_key(user_api_key.encrypted_key)
            if decrypted:
                if revocation_manager.is_api_key_revoked(decrypted):
                    logger.warning("cached_api_key_revoked", extra={"user_id": user_id})
                    self.forget_cached_key(user_id)
                    return None, True
                return decrypted, False

        # 2. Database on-demand lookup
        user = db.session.query(User).filter_by(id=user_id).first()
        if user and user.user_metadata:
            api_key_info = user.user_metadata.get('api_key', {})
            if api_key_info and api_key_info.get('encrypted'):
                decrypted, used_legacy_key = self._decrypt_with_source(api_key_info['encrypted'])
                if decrypted:
                    if revocation_manager.is_api_key_revoked(decrypted):
                        logger.warning("db_api_key_revoked", extra={"user_id": user_id})
                        return None, True

                    current_encrypted = api_key_info['encrypted']
                    if used_legacy_key:
                        # Opportunistic migration: re-encrypt onto the current key
                        # (API_KEY_ENCRYPTION_KEY, else SECRET_KEY's HKDF key) now that
                        # we have the plaintext, so it stops depending on the older key.
                        try:
                            current_encrypted = self._reencrypt_stored_key(user, decrypted)
                            db.session.commit()
                            logger.info("api_key_migrated_to_current_key", extra={"user_id": user_id})
                        except Exception as e:
                            db.session.rollback()
                            logger.warning("api_key_migration_failed", extra={"user_id": user_id, "error": str(e)})
                            current_encrypted = api_key_info['encrypted']

                    cached_key = UserAPIKey(
                        user_id=user_id,
                        api_key_hash=api_key_info.get('hash', ''),
                        api_key_name=api_key_info.get('name', ''),
                        status=APIKeyStatus(api_key_info.get('status', 'active')),
                        encrypted_key=current_encrypted
                    )
                    self._cache_key(cached_key)
                    return decrypted, False

        return None, False

    def get_user_api_key(self, user_id: int, for_use: bool = True) -> Optional[str]:
        """Get decrypted API key for user. Does NOT return system key if revoked.

        Users without their own key share the system key, up to SYSTEM_KEY_DAILY_LIMIT uses a day
        each; past that this returns '' (no key) so one account can't spend the shared quota.
        for_use=False only asks which key applies (status pages) and isn't counted.

        A deployment configured with an external LLM provider (LLM_PROVIDER) has one key for
        everybody: that provider's. Nobody needs a Gemini key of their own then, and there is no
        per-user share to count.
        """
        from utils import llm_provider
        if llm_provider.is_active():
            return llm_provider.active_key()
        try:
            own, revoked = self._own_key(user_id)
            if revoked:
                return ''  # None would make the caller use the shared key
            if own:
                return own

            # 3. Fallback to the shared system key, within the per-user daily allowance
            return self._system_key_for(user_id, for_use)

        except Exception as e:
            logger.error("get_user_api_key_failed", extra={"user_id": user_id, "error": str(e)})
            return ''  # no key for now: the shared one here would skip its daily limit

    def _system_key_for(self, user_id: int, for_use: bool) -> Optional[str]:
        system_key = os.environ.get('GEMINI_API_KEY')
        if not system_key or not for_use:
            return system_key
        client: Any = getattr(self.redis, 'redis_client', None)
        key = _system_key_uses_key(user_id)
        try:
            uses = client.incr(key)
            if uses == 1:
                client.expire(key, 2 * 86400)
        except Exception:
            # Redis is away or over its plan's limit: count in this process, so the shared key keeps its limit.
            with self.lock:
                uses = self.uses_without_redis[key] = self.uses_without_redis.get(key, 0) + 1
        if uses > SYSTEM_KEY_DAILY_LIMIT:
            logger.info("system_gemini_key_daily_limit_reached", extra={"user_id": user_id})
            return ''
        return system_key

    def gemini_fallback_key(self, user_id: int) -> Optional[str]:
        """With LLM_PROVIDER on: the Gemini key to use when the provider fails, the user's own first,
        then GEMINI_API_KEY; None if there is none or Google has it in a quota cooldown."""
        from utils import llm_provider
        from core import gemini_quota
        if not llm_provider.is_active():
            return None
        try:
            own, revoked = self._own_key(user_id)
        except Exception:
            own, revoked = None, False
        for key in ((None if revoked else own), os.environ.get('GEMINI_API_KEY')):
            if key and gemini_quota.cooldown_seconds(key) == 0:
                return key
        return None

    def has_gemini_allowance(self, user_id: int) -> bool:
        """Whether a Gemini call for this user would be allowed right now, without spending any of it.

        Lets background retries skip users who are rate limited or have used up their daily
        share of the system key, instead of enqueueing work that would only be deferred again.
        """
        if not self.check_user_rate_limit(user_id).get('can_make_request', True):
            return False
        key = self.get_user_api_key(user_id, for_use=False)
        if not key:
            return False
        from core import gemini_quota
        if gemini_quota.cooldown_seconds(key) > 0:
            # Out of quota until later, unless Gemini can stand in for the deployment's provider
            return self.gemini_fallback_key(user_id) is not None
        if key != os.environ.get('GEMINI_API_KEY'):
            return True  # their own key: only the rate limits above apply
        client = getattr(self.redis, 'redis_client', None)
        if client is None or not getattr(self.redis, 'connected', False):
            return True
        try:
            return int(client.get(_system_key_uses_key(user_id)) or 0) < SYSTEM_KEY_DAILY_LIMIT
        except Exception:
            return True

    def check_user_rate_limit(self, user_id: int) -> Dict:
        """Check rate limits using Redis atomic counters if available, with thread-safe memory fallback."""
        try:
            if self.redis and getattr(self.redis, 'connected', False):
                min_key, day_key, month_key = (key for key, _ in _quota_windows(user_id))

                c_min = int(self.redis.get_cache(min_key) or 0)
                c_day = int(self.redis.get_cache(day_key) or 0)
                c_mon = int(self.redis.get_cache(month_key) or 0)

                can_make = (
                    c_min < self.REQUESTS_PER_MINUTE and
                    c_day < self.REQUESTS_PER_DAY and
                    c_mon < self.REQUESTS_PER_MONTH
                )

                return {
                    'can_make_request': can_make,
                    'requests_last_minute': c_min,
                    'requests_today': c_day,
                    'requests_this_month': c_mon,
                    'minute_limit': self.REQUESTS_PER_MINUTE,
                    'daily_limit': self.REQUESTS_PER_DAY,
                    'monthly_limit': self.REQUESTS_PER_MONTH,
                    'wait_time_seconds': 60 if not can_make else 0
                }

            # Thread-safe in-memory fallback
            now = datetime.now(timezone.utc)
            with self.lock:
                if user_id not in self.rate_limit_cache:
                    self.rate_limit_cache[user_id] = {
                        'requests_last_minute': 0,
                        'requests_today': 0,
                        'requests_this_month': 0,
                        'minute_start': now,
                        'day_start': now,
                        'month_start': now
                    }

                rd = self.rate_limit_cache[user_id]
                if now - rd['minute_start'] > timedelta(minutes=1):
                    rd['requests_last_minute'] = 0
                    rd['minute_start'] = now

                if now.date() > rd['day_start'].date():
                    rd['requests_today'] = 0
                    rd['day_start'] = now

                if now.month != rd['month_start'].month or now.year != rd['month_start'].year:
                    rd['requests_this_month'] = 0
                    rd['month_start'] = now

                can_make = (
                    rd['requests_last_minute'] < self.REQUESTS_PER_MINUTE and
                    rd['requests_today'] < self.REQUESTS_PER_DAY and
                    rd['requests_this_month'] < self.REQUESTS_PER_MONTH
                )

                return {
                    'can_make_request': can_make,
                    'requests_last_minute': rd['requests_last_minute'],
                    'requests_today': rd['requests_today'],
                    'requests_this_month': rd['requests_this_month'],
                    'minute_limit': self.REQUESTS_PER_MINUTE,
                    'daily_limit': self.REQUESTS_PER_DAY,
                    'monthly_limit': self.REQUESTS_PER_MONTH,
                    'wait_time_seconds': 60 if not can_make else 0
                }

        except Exception as e:
            logger.error("check_user_rate_limit_failed", extra={"user_id": user_id, "error": str(e)})
            return {'can_make_request': False, 'wait_time_seconds': 60}

    def record_user_request(self, user_id: int):
        """Count one request in the current minute, day and month windows.

        Fixed windows: the counter key names its window, and its TTL is set once when the window
        starts. The old code re-set a 60 s / 1 day / 30 day TTL on every call, so an active user's
        counters never expired and they were eventually blocked for good.
        """
        try:
            client = getattr(self.redis, 'redis_client', None)
            if client is not None and getattr(self.redis, 'connected', False):
                for key, ttl in _quota_windows(user_id):
                    if client.incr(key) == 1:
                        client.expire(key, ttl)
                return

            # Thread-safe in-memory fallback
            now = datetime.now(timezone.utc)
            with self.lock:
                if user_id not in self.rate_limit_cache:
                    self.check_user_rate_limit(user_id)

                rd = self.rate_limit_cache[user_id]
                rd['requests_last_minute'] += 1
                rd['requests_today'] += 1
                rd['requests_this_month'] += 1

                if user_id in self.user_api_keys:
                    k = self.user_api_keys[user_id]
                    k.daily_requests += 1
                    k.monthly_requests += 1
                    k.last_used = now

        except Exception as e:
            logger.error("record_user_request_failed", extra={"user_id": user_id, "error": str(e)})

    def save_user_api_key_to_db(self, user_api_key: UserAPIKey, encrypted_key: str):
        """Save encrypted API key metadata to user model in database."""
        try:
            user = db.session.query(User).filter_by(id=user_api_key.user_id).first()
            if not user:
                raise ValueError(f"user {user_api_key.user_id} not found")

            metadata = dict(user.user_metadata) if user.user_metadata else {}
            metadata['api_key'] = {
                'encrypted': encrypted_key,
                'hash': user_api_key.api_key_hash,
                'name': user_api_key.api_key_name,
                'status': user_api_key.status.value,
                'created_at': user_api_key.created_at.isoformat() if user_api_key.created_at else datetime.now(timezone.utc).isoformat(),
                'last_used': iso_utc(user_api_key.last_used)
            }

            user.user_metadata = metadata
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(user, 'user_metadata')

            db.session.commit()
            logger.info("api_key_saved_to_db", extra={"user_id": user_api_key.user_id})

        except Exception as e:
            db.session.rollback()
            logger.error("save_user_api_key_to_db_failed", extra={"error": str(e)})
            raise

    def _stored_key_status(self, user_id: int) -> Optional[str]:
        """Status of the key saved in the database for this user, or None when there is none."""
        # One column, straight from the database: an already-loaded User may be stale.
        metadata = db.session.query(User.user_metadata).filter(User.id == user_id).scalar()
        info = (metadata or {}).get('api_key')
        if not info or not info.get('encrypted'):
            return None
        return info.get('status') or APIKeyStatus.ACTIVE.value

    def get_user_api_stats(self, user_id: int) -> Dict:
        """Get API usage stats for a user."""
        try:
            rate_status = self.check_user_rate_limit(user_id)
            cached = self._cached_key(user_id)
            if cached is not None:
                key_status = cached.status.value
            else:
                # The in-memory map is per process and filled on first use: after a restart, or
                # on another worker than the one the key was saved on, it is empty. Reading only
                # the map told users with a saved key that they had none.
                key_status = self._stored_key_status(user_id) or 'none'
            from utils import llm_provider
            if llm_provider.is_active():
                key_status = 'active'  # the deployment's provider serves everyone
            has_key = key_status != 'none'
            quota_wait = 0
            if has_key:
                from core import gemini_quota
                quota_wait = gemini_quota.cooldown_seconds(self.get_user_api_key(user_id, for_use=False))

            return {
                'user_id': user_id,
                'has_api_key': has_key,
                'api_key_status': key_status,
                'requests_last_minute': rate_status.get('requests_last_minute', 0),
                'requests_today': rate_status.get('requests_today', 0),
                'requests_this_month': rate_status.get('requests_this_month', 0),
                'minute_limit': self.REQUESTS_PER_MINUTE,
                'daily_limit': self.REQUESTS_PER_DAY,
                'monthly_limit': self.REQUESTS_PER_MONTH,
                'can_make_request': rate_status.get('can_make_request', True) and quota_wait == 0,
                # Google's own answer when the key ran out (free keys can be as low as 20 a day):
                # seconds until it may be used again, 0 when it can be used now.
                'quota_wait_seconds': quota_wait,
            }
        except Exception as e:
            logger.error("get_user_api_stats_failed", extra={"user_id": user_id, "error": str(e)})
            return {}


# Global instance
api_manager = MultiUserAPIManager()


def add_user_api_key(user_id: int, api_key: str, api_key_name: Optional[str] = None) -> bool:
    return api_manager.add_user_api_key(user_id, api_key, api_key_name)


def get_own_api_key(user_id: int) -> Optional[str]:
    """Only the key the user saved: never the shared system key or the deployment's LLM provider key."""
    try:
        own, revoked = api_manager._own_key(user_id)
    except Exception as e:
        logger.error("get_own_api_key_failed", extra={"user_id": user_id, "error": str(e)})
        return None
    return None if revoked else own


def get_user_api_key(user_id: int, for_use: bool = True) -> Optional[str]:
    return api_manager.get_user_api_key(user_id, for_use=for_use)


def check_user_rate_limit(user_id: int) -> Dict:
    return api_manager.check_user_rate_limit(user_id)


def gemini_fallback_key(user_id: int) -> Optional[str]:
    return api_manager.gemini_fallback_key(user_id)


def has_gemini_allowance(user_id: int) -> bool:
    return api_manager.has_gemini_allowance(user_id)


def record_user_request(user_id: int):
    api_manager.record_user_request(user_id)


def get_user_api_stats(user_id: int) -> Dict:
    return api_manager.get_user_api_stats(user_id)