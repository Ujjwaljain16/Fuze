import re
import secrets
import uuid
import random
import bcrypt
from datetime import datetime, timedelta
from typing import Tuple, Optional, Dict, Any
from models import User, TokenFamily
from core.events import UserRegistered
from core.logging_config import get_logger
from utils.cooperative import run_cpu_bound

logger = get_logger(__name__)

MAX_PASSWORD_BYTES = 72  # bcrypt ignores everything after this


class AuthError(Exception):
    """Base exception for authentication errors"""
    pass


class AuthenticationFailed(AuthError):
    """Raised when credentials don't match or account is locked"""
    pass


class RegistrationFailed(AuthError):
    """Raised when registration cannot proceed (e.g. conflict)"""
    pass


class AccountLinkRequired(AuthError):
    """A password account already uses this email; the owner must sign in and link the provider."""
    pass


def _supabase_field(supa_user: dict, name: str):
    return supa_user.get(name) or (supa_user.get('user') or {}).get(name)


class AuthService:
    """
    Standardized Authentication Service.
    Handles credential verification, hashing, registration facts, and OAuth identity creation.
    Enforces account lockout policies and identity facts strictly.
    """

    BCRYPT_WORK_FACTOR = 12

    def __init__(self, uow):
        self.uow = uow

    @property
    def work_factor(self) -> int:
        import os
        try:
            from flask import current_app
            if current_app and 'BCRYPT_LOG_ROUNDS' in current_app.config:
                return int(current_app.config['BCRYPT_LOG_ROUNDS'])
        except Exception:
            pass
        return int(os.environ.get('BCRYPT_LOG_ROUNDS', self.BCRYPT_WORK_FACTOR))

    def hash_password(self, password: str) -> str:
        """Generate memory-hard bcrypt hash"""
        if not password:
            raise ValueError("Password is required")
        salt = bcrypt.gensalt(rounds=self.work_factor)
        hashed = run_cpu_bound(bcrypt.hashpw, password.encode('utf-8'), salt)
        return hashed.decode('utf-8')

    def verify_password(self, password_hash: str, password: str) -> bool:
        """Verify password against hash, supporting both legacy werkzeug and bcrypt"""
        if not password or not password_hash:
            return False

        pass_bytes = password.encode('utf-8') if isinstance(password, str) else password

        if password_hash.startswith(('$2b$', '$2a$', '$2y$')):
            hash_bytes = password_hash.encode('utf-8') if isinstance(password_hash, str) else password_hash
            try:
                return run_cpu_bound(bcrypt.checkpw, pass_bytes, hash_bytes)
            except Exception as e:
                logger.error("bcrypt_verification_error", extra={"error": str(e)})
                return False

        try:
            from werkzeug.security import check_password_hash
            pass_str = password.decode('utf-8') if isinstance(password, bytes) else password
            return check_password_hash(password_hash, pass_str)
        except Exception as e:
            logger.error("legacy_password_verification_error", extra={"error": str(e)})
            return False

    def get_user_for_login(self, identifier: str) -> Optional[User]:
        """Pure persistence lookup for authentication workflows."""
        return self.uow.users.get_by_identifier(identifier)

    def register(self, username: str, email: str, password: str) -> User:
        """
        Factual registration. Enforces uniqueness via DB.
        Records UserRegistered event.
        """
        if not username or not email or not password:
            raise RegistrationFailed("All fields are required")

        hashed_password = self.hash_password(password)

        user = User(
            username=username.lower().strip(),
            email=email.lower().strip(),
            password_hash=hashed_password
        )

        self.uow.users.add(user)
        self.uow.flush()

        self.uow.emit(UserRegistered(user_id=user.id, email=user.email))
        return user

    def update_password(self, user_id: int, password_hash: str) -> None:
        """Pure persistence for password updates."""
        user = self.uow.users.get_by_id(user_id)
        if not user:
            raise AuthenticationFailed("User not found")

        user.password_hash = password_hash
        self.uow.users.add(user)

    def validate_password_strength(self, password: str) -> Tuple[bool, Optional[str]]:
        """Domain-level password complexity rules"""
        if not password or len(password) < 8:
            return False, 'Password must be at least 8 characters long'
        if len(password.encode('utf-8')) > MAX_PASSWORD_BYTES:
            return False, f'Password cannot be longer than {MAX_PASSWORD_BYTES} bytes'
        if not re.search(r'[A-Za-z]', password):
            return False, 'Password must contain at least one letter'
        if not re.search(r'[0-9]', password):
            return False, 'Password must contain at least one number'
        return True, None

    def check_username_availability(self, username: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """Check username availability using UoW repository layer."""
        if not username:
            return False, None, None

        clean_user = username.strip()

        existing = self.uow.users.get_existing_usernames([clean_user])
        if not existing:
            return True, None, None

        user_obj = self.uow.users.get_by_identifier(clean_user)
        exact_match = user_obj.username if user_obj and user_obj.username == clean_user else None
        case_match = user_obj.username if user_obj else None
        return False, exact_match, case_match

    def generate_username_suggestions(self, base_username: str, count: int = 3) -> list:
        """Efficiently generate available username suggestions using batch DB query."""
        base = re.sub(r'[^a-zA-Z0-9_-]', '', base_username)[:20].strip('_-')
        if not base:
            base = "user"

        candidates = []
        for i in range(1, 20):
            candidates.append(f"{base}{i}")
        for _ in range(10):
            candidates.append(f"{base}{random.randint(10, 99)}")
        for _ in range(5):
            candidates.append(f"{base}_{random.randint(100, 999)}")

        taken_set = self.uow.users.get_existing_usernames(candidates)
        available = [c for c in candidates if c.lower() not in taken_set]
        return available[:count]

    def generate_unique_username(self, base: str) -> str:
        """Generate a unique username sequentially (john -> john1 -> john2)."""
        cleaned_base = re.sub(r'[^a-zA-Z0-9_-]', '', base.split('@')[0])[:44].strip('_-') or 'user'

        candidates = [cleaned_base] + [f"{cleaned_base}{i}" for i in range(1, 100)]
        taken = self.uow.users.get_existing_usernames(candidates)

        for candidate in candidates:
            if candidate.lower() not in taken:
                return candidate

        return f"{cleaned_base}_{uuid.uuid4().hex[:6]}"

    def record_failed_login(self, user: User, lock_after: int = 5) -> Dict[str, Any]:
        """Increment failed login count and lock the account after `lock_after` failures."""
        now = datetime.utcnow()
        user.failed_login_count = (user.failed_login_count or 0) + 1
        user.last_failed_login = now

        is_locked = False
        if user.failed_login_count >= lock_after:
            user.account_locked_until = now + timedelta(minutes=15)
            is_locked = True

        self.uow.users.add(user)
        return {
            'failed_count': user.failed_login_count,
            'is_locked': is_locked,
            'locked_until': user.account_locked_until
        }

    def record_successful_login(self, user: User) -> None:
        """Reset failed login counters and set last login date within UoW."""
        user.failed_login_count = 0
        user.account_locked_until = None
        user.last_login = datetime.utcnow()
        self.uow.users.add(user)

    def handle_supabase_oauth(self, supa_user: dict) -> Tuple[User, str, str]:
        """
        Sign in with a verified Supabase identity: the account already linked to it, or a new one.

        An existing account is never joined by matching email alone. /register does not prove
        email ownership, so whoever registered an address first could otherwise keep a working
        password into the account its real owner later signs into with Google.
        """
        from flask_jwt_extended import create_access_token, create_refresh_token, decode_token

        email, google_id, supabase_id = self._verified_identity(supa_user)

        user = self._account_connected_to(google_id, supabase_id)
        if not user:
            if self.uow.users.get_by_email(email):
                raise AccountLinkRequired(
                    "An account with this email already exists. Sign in with your password, "
                    "then connect Google from your profile. Forgot the password? Reset it with Google."
                )
            username = self.generate_unique_username(email)
            user = User(
                username=username,
                email=email,
                # Unusable random password: OAuth accounts sign in through the provider.
                password_hash=self.hash_password(secrets.token_urlsafe(32)),
                provider_name='google',
                provider_user_id=google_id,
                user_metadata={'supabase_user_id': supabase_id}
            )
            self.uow.users.add(user)
            self.uow.flush()
            self.uow.emit(UserRegistered(user_id=user.id, email=user.email))

        family_id = str(uuid.uuid4())
        access = create_access_token(identity=str(user.id), additional_claims={'family_id': family_id})
        refresh = create_refresh_token(identity=str(user.id), additional_claims={'family_id': family_id})

        family = TokenFamily(
            user_id=user.id,
            family_id=family_id,
            current_jti=decode_token(refresh)['jti']
        )
        self.uow.token_families.add(family)

        return user, access, refresh

    def link_supabase_identity(self, user_id: int, supa_user: dict) -> User:
        """Attach a verified Google identity to the signed-in user's account."""
        email, google_id, supabase_id = self._verified_identity(supa_user)
        user = self.uow.users.get_by_id(user_id)
        if not user:
            raise AuthenticationFailed("User not found")
        if (user.email or '').lower() != email:
            raise AuthenticationFailed("That Google account uses a different email address than this account.")
        owner = self._account_connected_to(google_id, supabase_id)
        if owner and owner.id != user.id:
            raise AuthenticationFailed("That Google account is already connected to another account.")
        user.provider_name = 'google'
        user.provider_user_id = google_id
        self.uow.users.add(user)
        self.uow.flush()
        return user

    def reset_password_with_google(self, supa_user: dict, new_password: str) -> Tuple[User, str, str]:
        """Set a new password for whoever proves, through Google, that the account's email is theirs.

        Whoever held the account before keeps nothing: every session ends, and this Google account
        replaces any other one connected to it. Returns a new session, because the failed attempts
        that led here may have used up this client's logins. The caller has checked the password's strength.
        """
        from core.sessions import revoke_user_sessions

        email, google_id, supabase_id = self._verified_identity(supa_user)
        user = self._account_connected_to(google_id, supabase_id) or self.uow.users.get_by_email(email)
        if not user:
            raise AuthenticationFailed("No Fuze account uses that Google account's email address.")
        metadata = {**(user.user_metadata or {}), 'password_set': True}
        if user.provider_user_id not in (google_id, supabase_id):
            metadata.pop('api_key', None)  # may be the previous holder's Gemini key, which would see this user's pages
        user.password_hash = self.hash_password(new_password)
        user.provider_name = 'google'
        user.provider_user_id = google_id
        user.user_metadata = metadata
        self.record_successful_login(user)  # a locked account opens again
        revoke_user_sessions(self.uow, user.id, reason='password_reset')
        self.uow.flush()
        return self.handle_supabase_oauth(supa_user)

    def _account_connected_to(self, google_id: str, supabase_id: str) -> Optional[User]:
        user = self.uow.users.get_by_provider_id(google_id, provider_name='google')
        if not user and (user := self.uow.users.get_by_provider_id(supabase_id, provider_name='google')):
            user.provider_user_id = google_id  # connected when Supabase's id was the one stored
        return user

    @staticmethod
    def _verified_identity(supa_user: dict) -> Tuple[str, str, str]:
        """The email, Google's id and Supabase's id. Only Google's stays the same when the Supabase project is replaced."""
        email = (_supabase_field(supa_user, 'email') or '').lower().strip()
        supabase_id = _supabase_field(supa_user, 'id')
        if not email:
            raise RegistrationFailed("OAuth provider returned no email address")
        if not supabase_id:
            raise AuthenticationFailed("OAuth provider returned no user id")
        if not (_supabase_field(supa_user, 'email_confirmed_at') or _supabase_field(supa_user, 'confirmed_at')):
            raise AuthenticationFailed("Your Google email address is not verified.")
        # Supabase can confirm an email without proving it (sign-up with a password while its
        # confirmation emails are off). Only an address that Google itself vouches for counts.
        identities = _supabase_field(supa_user, 'identities') or []
        details = [i.get('identity_data') or {} for i in identities if i.get('provider') == 'google']
        google_id = next((d.get('sub') for d in details if d.get('email_verified') is True
                          and (d.get('email') or '').lower().strip() == email), None)
        if not google_id:
            raise AuthenticationFailed("Google has not verified that this email address is yours.")
        return email, str(google_id), str(supabase_id)
