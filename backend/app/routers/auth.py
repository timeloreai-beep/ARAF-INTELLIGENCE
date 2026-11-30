import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, TypeVar
from urllib.parse import urlencode

import httpx
import qrcode
from qrcode.image.svg import SvgPathImage
from pydantic import BaseModel, Field
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, Header, HTTPException, Request, UploadFile, File, Form, Query
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from ..config import get_settings
from ..dependencies import current_subject
from ..schemas import (
    KycSubmission,
    LoginRequest,
    MasterPasswordLogin,
    OtpSendRequest,
    OtpVerifyRequest,
    PinRequest,
    TokenResponse,
    TraderUidLoginRequest,
)
from ..security import (
    create_access_token,
    create_pbkdf2_pin,
    create_pin_session_token,
    decode_access_token,
    verify_pbkdf2_pin,
)
from ..services.telegram_payments import send_payment_proof

logger = logging.getLogger(__name__)
T = TypeVar("T")
router = APIRouter(prefix="/auth", tags=["auth"])
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OTP_TTL_SECONDS = 600
OTP_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
OTP_VERIFIED_TTL = timedelta(minutes=30)
PIN_MAX_ATTEMPTS = 5
PIN_LOCK_SECONDS = 900
MASTER_LOGIN_MAX_ATTEMPTS = 10
MASTER_LOGIN_WINDOW_SECONDS = 60


def _require_database(request: Request) -> Any:
    database = request.app.state.database
    if not database.enabled:
        raise HTTPException(status_code=503, detail="Authentication database unavailable")
    return database


def _require_redis(request: Request) -> Any:
    redis = request.app.state.redis
    if not redis.enabled:
        raise HTTPException(status_code=503, detail="Authentication rate-limit storage unavailable")
    return redis


@router.post("/master-login")
async def master_password_login(
    payload: MasterPasswordLogin,
    request: Request,
) -> dict[str, Any]:
    settings = get_settings()
    configured_password = settings.master_password
    if not configured_password and settings.app_env.lower() == "development":
        configured_password = settings.app_secret or settings.jwt_secret
    if not configured_password:
        raise HTTPException(
            status_code=503,
            detail="Master password is not configured",
        )

    client_ip = request.client.host if request.client else "unknown"
    redis = request.app.state.redis
    if redis.enabled:
        try:
            attempts = await redis.increment_with_expiry(
                f"auth:master-login:ip:{client_ip}",
                MASTER_LOGIN_WINDOW_SECONDS,
            )
        except RedisError as exc:
            logger.warning("Master login rate limit unavailable: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail="Authentication temporarily unavailable",
            ) from exc
    elif settings.app_env.lower() == "development":
        now = time.monotonic()
        counters = getattr(request.app.state, "master_login_attempts", {})
        attempts, expires_at = counters.get(client_ip, (0, 0.0))
        if expires_at <= now:
            attempts = 0
        attempts += 1
        counters[client_ip] = (attempts, now + MASTER_LOGIN_WINDOW_SECONDS)
        request.app.state.master_login_attempts = {
            ip: state for ip, state in counters.items() if state[1] > now
        }
    else:
        raise HTTPException(
            status_code=503,
            detail="Authentication temporarily unavailable",
        )
    if attempts > MASTER_LOGIN_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many login attempts")

    supplied_digest = hashlib.sha256(payload.password.encode("utf-8")).digest()
    configured_digest = hashlib.sha256(configured_password.encode("utf-8")).digest()
    if not hmac.compare_digest(supplied_digest, configured_digest):
        raise HTTPException(status_code=401, detail="Incorrect Master Password")

    try:
        token = create_access_token(
            "master-terminal",
            role="master",
            ttl_minutes=settings.pin_ttl_minutes,
        )
    except RuntimeError as exc:
        logger.error("Master session signing secret is not configured")
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured",
        ) from exc
    return {
        "success": True,
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.pin_ttl_minutes * 60,
    }


@router.get("/master-session")
async def verify_master_session(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, bool]:
    claims = request.state.auth_claims
    if subject != "master-terminal" or claims.get("role") != "master":
        raise HTTPException(status_code=401, detail="Invalid or expired master session")
    return {"success": True}


def _has_persistence(status: Any) -> bool:
    return bool(status.primary_applied or status.backup_applied)


def _subscription_expiry_is_active(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return False
    normalized = (
        expires_at.replace(tzinfo=timezone.utc)
        if expires_at.tzinfo is None
        else expires_at.astimezone(timezone.utc)
    )
    return normalized > datetime.now(timezone.utc)


async def _db_call(action: Awaitable[T], failure_detail: str) -> T:
    try:
        return await action
    except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
        logger.warning("%s: %s", failure_detail, type(exc).__name__)
        raise HTTPException(status_code=503, detail=failure_detail) from exc


def _otp_digest(email: str, purpose: str, code: str) -> str:
    settings = get_settings()
    secret = settings.app_secret or settings.jwt_secret
    if not secret:
        raise HTTPException(status_code=503, detail="OTP signing secret is not configured")
    value = f"{email.lower()}:{purpose}:{code}".encode()
    return hmac.new(secret.encode(), value, hashlib.sha256).hexdigest()


def _firebase_api_url() -> str:
    api_key = get_settings().firebase_web_api_key
    if not api_key:
        raise HTTPException(status_code=503, detail="Firebase identity API is not configured")
    return f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}"


async def _firebase_password_login(email: str, password: str) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.post(
                _firebase_api_url(),
                json={"email": email, "password": password, "returnSecureToken": True},
            )
    except httpx.HTTPError as exc:
        logger.warning("Firebase password login transport failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Identity provider unavailable") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Invalid identity provider response") from exc
    if response.status_code in (400, 401):
        error = data.get("error") if isinstance(data, dict) else None
        code = str(error.get("message", "")) if isinstance(error, dict) else ""
        if code in {
            "EMAIL_NOT_FOUND",
            "INVALID_PASSWORD",
            "INVALID_LOGIN_CREDENTIALS",
            "INVALID_EMAIL",
        }:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if code == "USER_DISABLED":
            raise HTTPException(status_code=403, detail="Account is disabled")
        if code == "TOO_MANY_ATTEMPTS_TRY_LATER":
            raise HTTPException(status_code=429, detail="Too many login attempts")
        raise HTTPException(status_code=502, detail="Identity provider request failed")
    if response.status_code >= 500 or response.status_code >= 300:
        raise HTTPException(status_code=502, detail="Identity provider request failed")
    if not isinstance(data, dict) or not data.get("idToken"):
        raise HTTPException(status_code=502, detail="Invalid identity provider response")
    return data


def _encrypt_kyc_pii(values: dict[str, str]) -> str:
    secret = get_settings().kyc_pii_encryption_key
    if not secret:
        raise HTTPException(status_code=503, detail="KYC encryption is not configured")
    key = hashlib.sha256(secret.encode()).digest()
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(key).encrypt(
        nonce,
        json.dumps(values, separators=(",", ":"), ensure_ascii=True).encode(),
        b"araf-kyc-v1",
    )
    return base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def _verified_pin_session(token: str | None, subject: str) -> bool:
    if not token:
        return False
    claims = decode_access_token(token)
    return bool(
        claims
        and claims.get("sub") == subject
        and claims.get("scope") == "pin_session"
    )


async def _otp_is_recently_verified(database: Any, email: str, purpose: str) -> bool:
    challenge = await _db_call(
        database.get_auth_otp(email, purpose), "OTP storage unavailable"
    )
    return bool(
        challenge
        and challenge.verified_at
        and not challenge.consumed_at
        and challenge.verified_at >= datetime.now(timezone.utc) - OTP_VERIFIED_TTL
    )


async def _ensure_user(database: Any, request: Request, subject: str) -> Any:
    user = await _db_call(
        database.get_app_user(subject), "User profile storage unavailable"
    )
    if user:
        return user
    claims = request.state.auth_claims
    status = await _db_call(
        database.upsert_app_user(
            external_subject=subject,
            provider="firebase",
            email=claims.get("email"),
            display_name=claims.get("name"),
            role="admin" if claims.get("role") == "admin" or claims.get("admin") is True else "user",
            is_active=True,
        ),
        "Could not persist user profile",
    )
    if not _has_persistence(status):
        raise HTTPException(status_code=503, detail="Could not persist user profile")
    return await _db_call(
        database.get_app_user(subject), "User profile storage unavailable"
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest) -> TokenResponse:
    email = payload.identifier.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=400, detail="Use an email address to sign in")
    data = await _firebase_password_login(email, payload.password)
    return TokenResponse(access_token=str(data["idToken"]))


@router.post("/resolve-trader-uid")
async def resolve_trader_uid(payload: TraderUidLoginRequest, request: Request) -> dict[str, Any]:
    database = _require_database(request)
    redis = _require_redis(request)
    client_ip = request.client.host if request.client else "unknown"
    try:
        if await redis.increment_with_expiry(f"auth:uid-login:ip:{client_ip}", 60) > 15:
            raise HTTPException(status_code=429, detail="Too many login attempts")
    except RedisError as exc:
        logger.warning("Trader UID login rate limiting unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Login rate limiting unavailable") from exc
    user = await _db_call(
        database.get_app_user_by_trader_uid(payload.trader_uid.strip().upper()),
        "User profile storage unavailable",
    )
    if not user or not user.email or not user.is_active:
        raise HTTPException(status_code=404, detail="Trader UID was not found")
    await _firebase_password_login(user.email, payload.password)
    return {"success": True, "email": user.email}


@router.post("/otp/send")
async def send_server_otp(
    payload: OtpSendRequest,
    request: Request,
) -> dict[str, Any]:
    email = payload.email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    database = _require_database(request)
    redis = _require_redis(request)
    client_ip = request.client.host if request.client else "unknown"
    try:
        rate = await redis.increment_with_expiry(f"auth:otp:ip:{client_ip}", 60)
        if rate > 10:
            raise HTTPException(status_code=429, detail="Too many OTP requests")
        allowed = await redis.set_if_absent(
            f"auth:otp:cooldown:{email}:{payload.purpose}", "1", OTP_COOLDOWN_SECONDS
        )
        if not allowed:
            raise HTTPException(status_code=429, detail="Please wait before requesting another OTP")
    except RedisError as exc:
        logger.warning("OTP rate limiting unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="OTP rate limiting unavailable") from exc

    settings = get_settings()
    if not settings.gmail_bridge_url or not settings.gmail_bridge_secret:
        await redis.delete(f"auth:otp:cooldown:{email}:{payload.purpose}")
        raise HTTPException(status_code=503, detail="OTP delivery is not configured")

    code = str(secrets.randbelow(900_000) + 100_000)
    challenge = await _db_call(
        database.get_auth_otp(email, payload.purpose), "OTP storage unavailable"
    )
    status = await database.upsert_auth_otp(
        id=challenge.id if challenge else str(uuid.uuid5(
            uuid.NAMESPACE_URL, f"auth-otp:{email}:{payload.purpose}"
        )),
        email=email,
        purpose=payload.purpose,
        code_hash=_otp_digest(email, payload.purpose, code),
        attempts=0,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=OTP_TTL_SECONDS),
        verified_at=None,
        consumed_at=None,
    )
    if not _has_persistence(status):
        await redis.delete(f"auth:otp:cooldown:{email}:{payload.purpose}")
        raise HTTPException(status_code=503, detail="Could not persist OTP challenge")

    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.post(
                settings.gmail_bridge_url,
                json={"secret": settings.gmail_bridge_secret, "to": email, "otp": code},
            )
    except httpx.HTTPError as exc:
        await database.delete_auth_otp(email, payload.purpose)
        await redis.delete(f"auth:otp:cooldown:{email}:{payload.purpose}")
        logger.warning("OTP delivery failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="OTP delivery failed") from exc
    try:
        delivery_result = response.json()
    except ValueError:
        delivery_result = None
    if (
        not response.is_success
        or not isinstance(delivery_result, dict)
        or delivery_result.get("success") is not True
    ):
        await database.delete_auth_otp(email, payload.purpose)
        await redis.delete(f"auth:otp:cooldown:{email}:{payload.purpose}")
        raise HTTPException(status_code=502, detail="OTP delivery failed")
    return {"success": True, "message": "Verification code sent"}


@router.post("/otp/verify")
async def verify_server_otp(
    payload: OtpVerifyRequest,
    request: Request,
) -> dict[str, Any]:
    email = payload.email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    database = _require_database(request)
    redis = _require_redis(request)
    challenge = await _db_call(
        database.get_auth_otp(email, payload.purpose), "OTP storage unavailable"
    )
    now = datetime.now(timezone.utc)
    if not challenge:
        raise HTTPException(status_code=404, detail="OTP challenge not found")
    if challenge.expires_at <= now or challenge.verified_at or challenge.consumed_at:
        raise HTTPException(status_code=400, detail="OTP is invalid or expired")
    attempts_key = f"auth:otp:attempts:{email}:{payload.purpose}"
    try:
        attempts = await redis.increment_with_expiry(attempts_key, OTP_TTL_SECONDS)
    except RedisError as exc:
        logger.warning("OTP attempt counter unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="OTP verification temporarily unavailable") from exc
    if attempts > OTP_MAX_ATTEMPTS:
        await database.delete_auth_otp(email, payload.purpose)
        raise HTTPException(status_code=429, detail="OTP attempt limit reached")
    expected = _otp_digest(email, payload.purpose, payload.code)
    if not hmac.compare_digest(challenge.code_hash, expected):
        await database.upsert_auth_otp(
            id=challenge.id,
            email=email,
            purpose=payload.purpose,
            code_hash=challenge.code_hash,
            attempts=attempts,
            expires_at=challenge.expires_at,
            verified_at=None,
            consumed_at=None,
        )
        raise HTTPException(status_code=401, detail="OTP is incorrect")
    status = await database.upsert_auth_otp(
        id=challenge.id,
        email=email,
        purpose=payload.purpose,
        code_hash=challenge.code_hash,
        attempts=attempts,
        expires_at=challenge.expires_at,
        verified_at=now,
        consumed_at=None,
    )
    if not _has_persistence(status):
        raise HTTPException(status_code=503, detail="Could not persist OTP verification")
    await redis.delete(attempts_key)
    return {"success": True, "message": "OTP verified"}


@router.post("/kyc")
async def submit_kyc(
    payload: KycSubmission,
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    database = _require_database(request)
    claims = request.state.auth_claims
    email = str(claims.get("email") or payload.email or "").strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=400, detail="Verified account email is required")
    otp_signup_verified = not bool(claims.get("email_verified")) and await _otp_is_recently_verified(
        database, email, "SIGNUP"
    )
    if not claims.get("email_verified") and not otp_signup_verified:
        raise HTTPException(status_code=403, detail="Verify your email before KYC submission")

    existing = await _db_call(
        database.get_kyc_record(subject), "KYC storage unavailable"
    )
    if existing:
        return {
            "success": True,
            "traderUid": existing.trader_uid,
            "kycStatus": existing.status,
        }

    user = await _ensure_user(database, request, subject)
    trader_uid = user.trader_uid
    if not trader_uid:
        for _ in range(5):
            candidate = f"AR{secrets.token_hex(4).upper()}"
            if not await _db_call(
                database.get_app_user_by_trader_uid(candidate),
                "User profile storage unavailable",
            ):
                trader_uid = candidate
                break
        if not trader_uid:
            raise HTTPException(status_code=503, detail="Could not allocate Trader UID")

    full_name = payload.full_name.strip()
    pan = payload.pan.upper()
    aadhaar = payload.aadhaar_last4
    pii = _encrypt_kyc_pii(
        {
            "email": email,
            "phone": payload.phone,
            "pan": pan,
            "aadhaar_last4": aadhaar,
            "dob": payload.dob or "",
        }
    )
    trial_expires_at = datetime.now(timezone.utc) + timedelta(days=30)
    kyc_status = await database.upsert_kyc_record(
        user_id=subject,
        trader_uid=trader_uid,
        full_name=full_name,
        pan_masked=f"{pan[:2]}******{pan[-2:]}",
        aadhaar_masked=f"XXXX-XXXX-{aadhaar}",
        income_bracket=payload.income_bracket or "-",
        experience=payload.experience or "-",
        authorized_segment=payload.authorized_segment,
        status="PENDING_ADMIN_REVIEW",
        encrypted_pii=pii,
        trial_expires_at=trial_expires_at,
        submitted_at=datetime.now(timezone.utc),
    )
    if not _has_persistence(kyc_status):
        raise HTTPException(status_code=503, detail="Could not persist KYC application")
    user_status = await _db_call(
        database.upsert_app_user(
            external_subject=subject,
            provider="firebase",
            email=email,
            display_name=full_name,
            trader_uid=trader_uid,
            role=user.role if user else "user",
            kyc_status="PENDING_ADMIN_REVIEW",
            is_active=True,
            is_vip_free=False,
            is_subscribed=True,
            subscription_expires_at=trial_expires_at,
        ),
        "Could not persist KYC profile",
    )
    if not _has_persistence(user_status):
        raise HTTPException(status_code=503, detail="Could not persist KYC profile")
    if otp_signup_verified:
        consumed = await _db_call(
            database.consume_auth_otp(email, "SIGNUP"), "Could not consume signup OTP"
        )
        if not _has_persistence(consumed):
            raise HTTPException(status_code=503, detail="Could not consume signup OTP")
    return {
        "success": True,
        "traderUid": trader_uid,
        "kycStatus": "PENDING_ADMIN_REVIEW",
    }


@router.post("/pin/verify")
async def verify_pin(
    payload: PinRequest,
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    database = _require_database(request)
    redis = _require_redis(request)
    credential = await _db_call(
        database.get_pin_credential(subject), "PIN storage unavailable"
    )
    if not credential:
        raise HTTPException(status_code=404, detail="PIN is not configured")
    attempts_key = f"auth:pin:attempts:{subject}"
    try:
        attempts_value = await redis.get(attempts_key)
        if attempts_value and int(attempts_value) >= PIN_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="PIN is locked; try again later")
    except (RedisError, ValueError) as exc:
        logger.warning("PIN attempt counter unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="PIN verification temporarily unavailable") from exc
    if not verify_pbkdf2_pin(payload.pin, credential.salt_hex, credential.pin_hash):
        try:
            attempts = await redis.increment_with_expiry(attempts_key, PIN_LOCK_SECONDS)
        except RedisError as exc:
            logger.warning("PIN attempt counter unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="PIN verification temporarily unavailable") from exc
        if attempts >= PIN_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="PIN attempt limit reached")
        raise HTTPException(status_code=401, detail="PIN is incorrect")
    await redis.delete(attempts_key)
    try:
        pin_token = create_pin_session_token(subject)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"success": True, "pinToken": pin_token}


@router.post("/pin")
async def set_master_pin(
    payload: PinRequest,
    request: Request,
    x_pin_token: str | None = Header(default=None, alias="X-Pin-Token"),
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    database = _require_database(request)
    redis = _require_redis(request)
    credential = await _db_call(
        database.get_pin_credential(subject), "PIN storage unavailable"
    )
    reset_verified = False
    if credential:
        claims = request.state.auth_claims
        email = str(claims.get("email") or "").lower()
        reset_verified = bool(
            email and await _otp_is_recently_verified(database, email, "PIN_RESET")
        )
        if not _verified_pin_session(x_pin_token, subject) and not reset_verified:
            raise HTTPException(status_code=403, detail="An active PIN session or verified reset OTP is required")

    await _ensure_user(database, request, subject)
    hashed = create_pbkdf2_pin(payload.pin)
    status = await database.upsert_pin_credential(user_id=subject, **hashed)
    if not _has_persistence(status):
        raise HTTPException(status_code=503, detail="Could not persist PIN")
    await redis.delete(f"auth:pin:attempts:{subject}")
    claims = request.state.auth_claims
    email = str(claims.get("email") or "").lower()
    if email and reset_verified:
        consumed = await _db_call(
            database.consume_auth_otp(email, "PIN_RESET"),
            "Could not consume PIN reset OTP",
        )
        if not _has_persistence(consumed):
            raise HTTPException(status_code=503, detail="Could not consume PIN reset OTP")
    try:
        pin_token = create_pin_session_token(subject)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"success": True, "pinToken": pin_token}


@router.get("/master-user")
async def get_master_user(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    database = _require_database(request)
    user = await _db_call(
        database.get_app_user(subject), "User profile storage unavailable"
    )
    if not user:
        raise HTTPException(status_code=404, detail="User profile not found")
    kyc = await _db_call(
        database.get_kyc_record(subject), "KYC storage unavailable"
    )
    prefs = await _db_call(
        database.get_user_preferences(subject), "Preference storage unavailable"
    )
    profile = {
        "email": user.email,
        "fullName": kyc.full_name if kyc else user.display_name,
        "traderUid": user.trader_uid,
        "kycStatus": user.kyc_status,
        "panMasked": kyc.pan_masked if kyc else None,
        "aadhaarMasked": kyc.aadhaar_masked if kyc else None,
        "authorizedSegment": kyc.authorized_segment if kyc else None,
        "trialExpiresAt": kyc.trial_expires_at.isoformat() if kyc else None,
        "subscriptionExpiresAt": (
            user.subscription_expires_at.isoformat()
            if user.subscription_expires_at
            else (kyc.trial_expires_at.isoformat() if kyc else None)
        ),
        "isVipFree": user.is_vip_free,
        "isSubscribed": bool(
            user.is_vip_free or _subscription_expiry_is_active(user.subscription_expires_at)
        ),
        "isActive": user.is_active,
    }
    return {
        "success": True,
        "hasPin": await _db_call(
            database.get_pin_credential(subject), "PIN storage unavailable"
        ) is not None,
        "fullData": {"profile": profile, "preferences": prefs.preferences if prefs else {}},
    }


@router.get("/subscription/upi-intent")
async def create_subscription_upi_intent(
    request: Request,
    subject: str = Depends(current_subject),
    months: int = Query(default=1, ge=1, le=12),
) -> dict[str, Any]:
    if not isinstance(months, int):
        months = 1
    settings = get_settings()
    upi_id = settings.admin_upi_id.strip()
    merchant_name = settings.admin_name.strip()
    if (
        not upi_id
        or "@" not in upi_id
        or any(character.isspace() for character in upi_id)
        or not merchant_name
    ):
        raise HTTPException(
            status_code=503,
            detail="Merchant UPI payment details are not configured",
        )

    database = _require_database(request)
    user = await _db_call(
        database.get_app_user(subject), "Subscription storage unavailable"
    )
    if not user:
        raise HTTPException(status_code=404, detail="User profile not found")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account access is disabled")
    if user.is_vip_free or _subscription_expiry_is_active(user.subscription_expires_at):
        raise HTTPException(status_code=409, detail="Subscription is already active")

    configuration = await _db_call(
        database.get_system_configuration(), "Subscription pricing is unavailable"
    )
    monthly_amount = (
        float(configuration.global_monthly_fee_inr)
        if configuration
        else 299.0
    )
    amount = monthly_amount * months
    intent_uri = "upi://pay?" + urlencode(
        {
            "pa": upi_id,
            "pn": merchant_name,
            "am": f"{amount:.2f}".rstrip("0").rstrip("."),
            "cu": "INR",
            "tn": f"ARAF-Terminal-Sub-{subject}-{months}M",
        }
    )
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=4,
    )
    qr.add_data(intent_uri)
    qr.make(fit=True)
    qr_svg = qr.make_image(image_factory=SvgPathImage).to_string().decode("utf-8")
    return {
        "success": True,
        "user_id": subject,
        "amount_inr": amount,
        "months": months,
        "intent_uri": intent_uri,
        "qr_svg": qr_svg,
        "upi_id": upi_id,
        "merchant_name": merchant_name,
    }


@router.post("/subscription/payment-proof")
async def submit_subscription_payment_proof(
    request: Request,
    subject: str = Depends(current_subject),
    months: int = Form(ge=1, le=12),
    proof: UploadFile = File(...),
    utr: str | None = Form(default=None, max_length=64, pattern=r"^[A-Za-z0-9]{10,64}$"),
) -> dict[str, Any]:
    if proof.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="Payment proof must be JPEG, PNG, or WebP")
    image_bytes = await proof.read()
    if not image_bytes:
        raise HTTPException(status_code=422, detail="Payment proof is empty")
    if len(image_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Payment proof exceeds 5 MB")

    database = _require_database(request)
    user = await _db_call(
        database.get_app_user(subject), "Payment proof profile storage unavailable"
    )
    if not user:
        raise HTTPException(status_code=404, detail="User profile not found")
    email = str(user.email or "").strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=422, detail="Verified account email is required")

    configuration = await _db_call(
        database.get_system_configuration(), "Subscription pricing is unavailable"
    )
    monthly_amount = (
        float(configuration.global_monthly_fee_inr)
        if configuration
        else 299.0
    )
    payment_id = str(uuid.uuid4())
    proof_sha256 = hashlib.sha256(image_bytes).hexdigest()
    payment_status = await _db_call(
        database.upsert_subscription_payment_proof(
            id=payment_id,
            user_id=subject,
            email=email,
            months=months,
            amount_inr=monthly_amount * months,
            utr=utr,
            proof_sha256=proof_sha256,
            status="PENDING",
            telegram_message_id=None,
            processed_at=None,
        ),
        "Could not persist subscription payment proof",
    )
    if not _has_persistence(payment_status):
        raise HTTPException(
            status_code=503,
            detail="Subscription payment proof could not be persisted",
        )
    try:
        result = await send_payment_proof(
            subject=subject,
            email=email,
            months=months,
            image_bytes=image_bytes,
            filename=proof.filename or "payment-proof.jpg",
            amount_inr=monthly_amount * months,
            payment_id=payment_id,
            utr=utr,
        )
    except (RuntimeError, httpx.HTTPError) as exc:
        logger.exception("Could not relay subscription payment proof")
        raise HTTPException(
            status_code=503,
            detail="Payment proof relay is unavailable",
        ) from exc
    await _db_call(
        database.upsert_subscription_payment_proof(
            id=payment_id,
            user_id=subject,
            email=email,
            months=months,
            amount_inr=monthly_amount * months,
            proof_sha256=proof_sha256,
            status="PENDING",
            telegram_message_id=str(result["message_id"]),
            processed_at=None,
        ),
        "Could not persist Telegram payment proof metadata",
    )
    return {
        "success": True,
        "email": email,
        "months": months,
        "telegram_message_id": result["message_id"],
    }


@router.post("/master-user")
async def save_master_user(
    payload: dict[str, Any],
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    database = _require_database(request)
    full_data = payload.get("fullData", payload)
    if not isinstance(full_data, dict):
        raise HTTPException(status_code=422, detail="fullData must be an object")
    preferences = full_data.get("preferences", {})
    if not isinstance(preferences, dict):
        raise HTTPException(status_code=422, detail="preferences must be an object")
    allowed = {"voiceLang", "newsLang", "aiChatLang"}
    safe_preferences = {
        key: str(value)[:255]
        for key, value in preferences.items()
        if key in allowed and isinstance(value, (str, int, float, bool))
    }
    status = await _db_call(
        database.upsert_user_preferences(subject, safe_preferences),
        "Could not persist user preferences",
    )
    if not _has_persistence(status):
        raise HTTPException(status_code=503, detail="Could not persist user preferences")
    return {"success": True}


@router.post("/logout")
async def logout_session(
    request: Request,
    authorization: str | None = Header(default=None),
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    redis = request.app.state.redis
    if not redis.enabled:
        raise HTTPException(status_code=503, detail="Session revocation storage unavailable")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = authorization.removeprefix("Bearer ").strip()
    expires_at = int(request.state.auth_claims.get("exp", 0))
    ttl = max(1, expires_at - int(time.time()))
    token_key = hashlib.sha256(token.encode()).hexdigest()
    try:
        await redis.set(f"auth:revoked-token:{token_key}", "1", ttl_seconds=ttl)
        await redis.delete(f"session:{subject}")
    except RedisError as exc:
        logger.warning("Could not revoke user session: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not revoke user session") from exc
    return {"success": True}


@router.post("/session")
async def sync_authenticated_session(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    claims = request.state.auth_claims
    database = request.app.state.database
    redis = request.app.state.redis
    role = "admin" if claims.get("role") == "admin" or claims.get("admin") is True else "user"
    persistence: dict[str, object] = {}

    if database.enabled:
        try:
            status = await database.upsert_app_user(
                external_subject=subject,
                provider="firebase",
                email=claims.get("email"),
                display_name=claims.get("name"),
                role=role,
                is_active=True,
            )
            persistence["postgres"] = status.as_dict()
        except (SQLAlchemyError, RuntimeError, OSError, TimeoutError):
            logger.exception("Could not persist authenticated user profile")
            persistence["postgres"] = {"health": "error"}
    else:
        persistence["postgres"] = {"health": "not_configured"}

    if redis.enabled:
        try:
            expires_at = int(claims.get("exp", 0))
            ttl = max(1, min(expires_at - int(time.time()), 3600))
            await redis.set_json(
                f"session:{subject}",
                {
                    "subject": subject,
                    "provider": "firebase",
                    "role": role,
                    "expires_at": expires_at,
                },
                ttl_seconds=ttl,
            )
            persistence["redis"] = "stored"
        except (RedisError, TypeError, ValueError):
            logger.exception("Could not cache authenticated session")
            persistence["redis"] = "error"
    else:
        persistence["redis"] = "not_configured"

    degraded = any(
        value.get("health") != "healthy"
        if isinstance(value, dict)
        else value in {"error", "not_configured"}
        for value in persistence.values()
    )
    return {
        "success": True,
        "subject": subject,
        "role": role,
        "persistence": persistence,
        "persistence_degraded": degraded,
    }


# =====================================================================
# Account Deletion Endpoints (Module 9 - GDPR Compliant)
# =====================================================================

class AccountDeletionRequest(BaseModel):
    pass


class AccountDeletionCancelRequest(BaseModel):
    pass


class AccountDeletionStatusResponse(BaseModel):
    deletion_status: str
    deletion_requested_at: str | None = None
    cancellation_window_ends_at: str | None = None
    can_cancel: bool = False


@router.post("/account-deletion/request", response_model=dict)
async def request_account_deletion(
    request: Request,
    body: AccountDeletionRequest,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    """Request permanent account deletion with 15-second cancellation window."""
    database = _require_database(request)
    
    # Check if user already has a pending deletion request
    existing = await database.get_deletion_request_by_user(subject)
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Deletion request already pending. Expires at {existing.cancellation_window_ends_at.isoformat() if existing.cancellation_window_ends_at else 'unknown'}",
        )
    
    # Check if user is already in deletion process
    user = await database.get_app_user(subject)
    if user and user.deletion_status != "ACTIVE":
        raise HTTPException(
            status_code=409,
            detail=f"Account already in deletion process: {user.deletion_status}",
        )
    
    # Create deletion request with 15-second cancellation window
    from datetime import datetime, timedelta, timezone
    request_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    cancellation_ends = now + timedelta(seconds=15)
    
    status = await database.upsert_deletion_request(
        id=request_id,
        user_id=subject,
        status="PENDING",
        requested_at=now,
        cancellation_window_ends_at=cancellation_ends,
    )
    
    if not (status.primary_applied or status.backup_applied):
        raise HTTPException(status_code=503, detail="Could not create deletion request")
    
    # Update user deletion status
    await _db_call(
        database.upsert_app_user(
            external_subject=subject,
            provider="firebase",
            email="",
            deletion_status="DELETION_PENDING",
            deletion_requested_at=now,
        ),
        "Could not update user deletion status",
    )
    
    return {
        "success": True,
        "request_id": request_id,
        "cancellation_window_ends_at": cancellation_ends.isoformat(),
        "message": "Deletion requested. You have 15 seconds to cancel.",
    }


@router.get("/account-deletion/status", response_model=AccountDeletionStatusResponse)
async def get_account_deletion_status(
    request: Request,
    subject: str = Depends(current_subject),
) -> AccountDeletionStatusResponse:
    """Get current account deletion status for the authenticated user."""
    database = request.app.state.database
    
    deletion_req = await database.get_deletion_request_by_user(subject)
    user = await database.get_app_user(subject)
    
    if not deletion_req:
        return AccountDeletionStatusResponse(
            deletion_status=user.deletion_status if user else "ACTIVE",
            deletion_requested_at=user.deletion_requested_at.isoformat() if user and user.deletion_requested_at else None,
            can_cancel=False,
        )
    
    now = datetime.now(timezone.utc)
    can_cancel = deletion_req.cancellation_window_ends_at and deletion_req.cancellation_window_ends_at > datetime.now(timezone.utc)
    
    return AccountDeletionStatusResponse(
        deletion_status="DELETION_PENDING",
        deletion_requested_at=deletion_req.requested_at.isoformat(),
        cancellation_window_ends_at=deletion_req.cancellation_window_ends_at.isoformat() if deletion_req.cancellation_window_ends_at else None,
        can_cancel=can_cancel,
    )


@router.post("/account-deletion/cancel", response_model=dict)
async def cancel_account_deletion(
    request: Request,
    body: AccountDeletionCancelRequest,
    subject: str = Depends(current_subject),
) -> dict[str, Any]:
    """Cancel a pending account deletion request (only within 15-second window)."""
    database = request.app.state.database
    
    deletion_req = await database.get_deletion_request_by_user(subject)
    if not deletion_req:
        raise HTTPException(status_code=404, detail="No pending deletion request found")
    
    if deletion_req.cancellation_window_ends_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="Cancellation window has expired. Contact support or wait for admin review.",
        )
    
    # Cancel the deletion request
    status = await database.claim_deletion_request(
        request_id=deletion_req.id,
        action="REJECT",  # Using REJECT to cancel
        approver_id=subject,  # Self-cancel
    )
    
    if not status:
        raise HTTPException(status_code=503, detail="Could not cancel deletion request")
    
    # Restore user status
    await _db_call(
        database.upsert_app_user(
            external_subject=subject,
            provider="firebase",
            email="",
            deletion_status="ACTIVE",
            deletion_requested_at=None,
        ),
        "Could not restore user status",
    )
    
    return {"success": True, "message": "Account deletion cancelled successfully"}
