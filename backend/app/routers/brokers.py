from __future__ import annotations

import ast
import logging
import math
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from pymongo.errors import PyMongoError

from ..brokers.coindcx import CoinDCXAdapter
from ..brokers.shoonya import ShoonyaAdapter
from ..config import get_settings
from ..dependencies import current_subject
from ..models import BrokerVault
from ..security import decrypt_broker_session, encrypt_broker_session
from ..services.risk_persistence import is_persistence_degraded

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/brokers", tags=["brokers"])


class ShoonyaQuoteRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    exchange: Literal["NSE", "BSE", "NFO", "BFO"]


class CoinDCXQuoteRequest(BaseModel):
    symbol: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_/-]+$")


class BrokerVaultSaveRequest(BaseModel):
    broker: str = Field(pattern=r"^(SHOONYA|COINDCX)$")
    payload: dict


class ShoonyaAutoLoginRequest(BaseModel):
    uid: str | None = None
    vendorCode: str | None = None
    password: str | None = None
    factor2: str | None = None
    apiKey: str | None = None


class BrokerVaultStatusResponse(BaseModel):
    broker: str
    linked: bool
    status: str
    updated_at: str | None = None


def _quote_dict(quote, requested_symbol: str) -> dict:
    return {
        "symbol": quote.symbol or requested_symbol,
        "exchange": quote.exchange,
        "price": quote.price,
        "high": quote.high,
        "low": quote.low,
        "volume": quote.volume,
        "source": quote.source,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _normalize_position(row: dict, broker: str) -> dict:
    symbol = str(row.get("tsym") or row.get("pair") or row.get("symbol") or row.get("token") or "")
    exchange = (
        broker
        if broker == "COINDCX"
        else str(row.get("exch") or row.get("exchange") or broker).upper()
    )
    quantity = float(row.get("netqty", row.get("active_pos", row.get("quantity", 0))) or 0)
    average_price = float(
        row.get("netavgprc", row.get("avg_price", row.get("average_price", 0))) or 0
    )
    unrealized_pnl = float(row.get("urmtom", row.get("unrealized_pnl", 0)) or 0)
    realized_pnl = float(row.get("rpnl", row.get("realized_pnl", 0)) or 0)
    if not symbol or not all(
        math.isfinite(value)
        for value in (quantity, average_price, unrealized_pnl, realized_pnl)
    ):
        raise ValueError("Broker position contains invalid instrument or numeric data")
    return {
        "symbol": symbol,
        "exchange": exchange,
        "side": "LONG" if quantity > 0 else "SHORT" if quantity < 0 else "FLAT",
        "quantity": abs(quantity),
        "average_price": average_price or None,
        "unrealized_pnl": unrealized_pnl,
        "realized_pnl": realized_pnl,
        "is_open": quantity != 0,
        "payload": row,
    }


async def _persist_positions(
    request: Request,
    subject: str,
    broker: str,
    positions: list[dict],
) -> dict:
    database = request.app.state.database
    mongo = request.app.state.mongo
    persistence: dict = {}

    if database.enabled:
        exchanges = {"COINDCX"} if broker == "COINDCX" else {"NSE", "BSE", "NFO", "BFO"}
        existing = []
        for exchange in exchanges:
            existing.extend(await database.list_positions(subject, exchange))

        normalized = [_normalize_position(row, broker) for row in positions]
        current_keys = {(item["symbol"], item["exchange"]) for item in normalized}
        statuses = []
        for item in normalized:
            status = await database.upsert_position(user_id=subject, **item)
            statuses.append(status)
        for old in existing:
            key = (old.symbol, old.exchange)
            if old.is_open and key not in current_keys:
                status = await database.upsert_position(
                    user_id=subject,
                    symbol=old.symbol,
                    exchange=old.exchange,
                    side="FLAT",
                    quantity=0,
                    average_price=old.average_price,
                    unrealized_pnl=0,
                    realized_pnl=old.realized_pnl,
                    is_open=False,
                    payload={"sync": "broker_snapshot_absent", "broker": broker},
                )
                statuses.append(status)
        persistence["postgres"] = {
            "health": (
                "offline"
                if statuses and not any(s.primary_applied or s.backup_applied for s in statuses)
                else "healthy"
                if not statuses or all(s.replicated for s in statuses)
                else "partial"
            ),
            "records": len(statuses),
            "writes": [status.as_dict() for status in statuses],
        }
    else:
        normalized = [_normalize_position(row, broker) for row in positions]
        persistence["postgres"] = {"health": "not_configured"}

    if mongo.enabled:
        try:
            await mongo.insert(
                "position_snapshots",
                {
                    "subject": subject,
                    "broker": broker,
                    "positions": positions,
                    "created_at": datetime.now(timezone.utc),
                },
            )
            persistence["mongodb"] = "stored"
        except PyMongoError:
            logger.exception("Could not persist broker position history")
            persistence["mongodb"] = "error"
    else:
        persistence["mongodb"] = "not_configured"
    return persistence


def _memory_broker_vaults(request: Request) -> dict[tuple[str, str], str]:
    vaults = getattr(request.app.state, "broker_vault_memory", None)
    if vaults is None:
        vaults = {}
        request.app.state.broker_vault_memory = vaults
    return vaults


def _memory_shoonya_sessions(request: Request) -> dict[str, dict]:
    sessions = getattr(request.app.state, "shoonya_session_memory", None)
    if sessions is None:
        sessions = {}
        request.app.state.shoonya_session_memory = sessions
    return sessions


async def _ensure_master_owner(request: Request, subject: str) -> None:
    claims = getattr(request.state, "auth_claims", {})
    if subject != "master-terminal" or claims.get("role") != "master":
        return
    database = request.app.state.database
    if not database.enabled:
        return
    try:
        status = await database.upsert_app_user(
            external_subject=subject,
            provider="master",
            display_name="Personal Owner",
            role="master",
            kyc_status="VERIFIED_COMPLIANT",
            is_active=True,
        )
        if not (status.primary_applied or status.backup_applied):
            logger.warning("Master owner record could not be persisted; using vault fallback")
    except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
        logger.warning("Master owner upsert failed: %s", type(exc).__name__)


async def _store_broker_vault(
    request: Request, subject: str, broker: str, encrypted_payload: str
) -> str:
    await _ensure_master_owner(request, subject)
    database = request.app.state.database
    if database.enabled:
        try:
            status = await database.upsert_broker_vault(
                subject, broker, encrypted_payload
            )
            if status.primary_applied or status.backup_applied:
                _memory_broker_vaults(request)[(subject, broker)] = encrypted_payload
                return getattr(
                    status,
                    "health",
                    "healthy" if status.primary_applied and status.backup_applied else "partial",
                )
        except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
            logger.warning("Relational broker vault write failed: %s", type(exc).__name__)

    mongo = getattr(request.app.state, "mongo", None)
    if mongo is not None and mongo.enabled:
        try:
            if await mongo.upsert_broker_vault(subject, broker, encrypted_payload):
                _memory_broker_vaults(request)[(subject, broker)] = encrypted_payload
                return "mongodb"
        except PyMongoError as exc:
            logger.warning("MongoDB broker vault write failed: %s", type(exc).__name__)

    _memory_broker_vaults(request)[(subject, broker)] = encrypted_payload
    return "memory"


async def _get_broker_vault(request: Request, subject: str, broker: str):
    database = request.app.state.database
    if database.enabled:
        try:
            vault = await database.get_broker_vault(subject, broker)
            if vault:
                return vault
        except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
            logger.warning("Relational broker vault read failed: %s", type(exc).__name__)

    mongo = getattr(request.app.state, "mongo", None)
    if mongo is not None and mongo.enabled:
        try:
            record = await mongo.get_broker_vault(subject, broker)
            if record:
                return SimpleNamespace(
                    encrypted_payload=record["encrypted_payload"],
                    status=record.get("status", "active"),
                    updated_at=record.get("updated_at"),
                )
        except PyMongoError as exc:
            logger.warning("MongoDB broker vault read failed: %s", type(exc).__name__)

    encrypted_payload = _memory_broker_vaults(request).get((subject, broker))
    if encrypted_payload:
        return SimpleNamespace(encrypted_payload=encrypted_payload, status="active")
    return None


async def _delete_broker_vault(request: Request, subject: str, broker: str) -> str:
    database = request.app.state.database
    stored = False
    if database.enabled:
        try:
            status = await database.delete_broker_vault(subject, broker)
            stored = status.primary_applied or status.backup_applied
        except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
            logger.warning("Relational broker vault delete failed: %s", type(exc).__name__)

    mongo = getattr(request.app.state, "mongo", None)
    if mongo is not None and mongo.enabled:
        try:
            stored = await mongo.delete_broker_vault(subject, broker) or stored
        except PyMongoError as exc:
            logger.warning("MongoDB broker vault delete failed: %s", type(exc).__name__)

    _memory_broker_vaults(request).pop((subject, broker), None)
    return "stored" if stored else "memory"


async def _coindcx_adapter(request: Request, subject: str) -> CoinDCXAdapter:
    try:
        vault = await _get_broker_vault(request, subject, "COINDCX")
    except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
        logger.exception("Could not load CoinDCX credentials from the user vault")
        raise HTTPException(status_code=503, detail="CoinDCX credential vault unavailable") from exc
    if not vault:
        raise HTTPException(status_code=404, detail="CoinDCX credentials are not configured")
    try:
        credentials = ast.literal_eval(decrypt_broker_session(vault.encrypted_payload))
    except (SyntaxError, ValueError, RuntimeError) as exc:
        logger.warning("Stored CoinDCX credentials could not be decrypted")
        raise HTTPException(status_code=503, detail="Stored CoinDCX credentials are invalid") from exc
    if not isinstance(credentials, dict):
        raise HTTPException(status_code=503, detail="Stored CoinDCX credentials are invalid")
    api_key = credentials.get("coindcxKey")
    api_secret = credentials.get("coindcxSecret")
    if not isinstance(api_key, str) or not api_key or not isinstance(api_secret, str) or not api_secret:
        raise HTTPException(status_code=503, detail="Stored CoinDCX credentials are incomplete")

    adapters = getattr(request.app.state, "coindcx_adapters", None)
    if adapters is None:
        adapters = {}
        request.app.state.coindcx_adapters = adapters
    adapter = adapters.get(subject)
    if adapter and adapter.api_key == api_key and adapter.api_secret == api_secret:
        return adapter
    if adapter:
        await adapter.stop_watchdog()

    app = request.app

    async def sync_after_reconnect(reconnected_adapter: CoinDCXAdapter) -> None:
        try:
            rows = await reconnected_adapter.get_positions()
            persistence = await _persist_positions(
                SimpleNamespace(app=app),
                subject,
                "COINDCX",
                rows,
            )
        except (
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OSError,
            TimeoutError,
            SQLAlchemyError,
            httpx.HTTPError,
        ) as exc:
            raise RuntimeError("CoinDCX reconnected, but position synchronization failed") from exc
        if persistence.get("postgres", {}).get("health") != "healthy":
            raise RuntimeError("CoinDCX reconnected, but position synchronization was incomplete")

    adapter = CoinDCXAdapter(
        api_key=api_key,
        api_secret=api_secret,
        on_reconnect=sync_after_reconnect,
    )
    adapters[subject] = adapter
    return adapter


async def _cached_quote(request: Request, key: str) -> dict | None:
    redis = request.app.state.redis
    if not redis.enabled:
        return None
    try:
        return await redis.get_json(key)
    except (RedisError, ValueError):
        logger.exception("Could not read broker quote cache")
        return None


async def _persist_quote(
    request: Request,
    subject: str,
    record: dict,
    cache_key: str,
) -> dict[str, str]:
    result: dict[str, str] = {}
    database = request.app.state.database
    mongo = request.app.state.mongo
    redis = request.app.state.redis
    document = {"subject": subject, **record}

    if database.enabled:
        try:
            status = await database.persist_quote(subject, record)
            result["postgres"] = status.health
            result["postgres_replication"] = status.as_dict()
        except SQLAlchemyError:
            logger.exception("Could not persist broker quote to relational database")
            result["postgres"] = "error"
    else:
        result["postgres"] = "not_configured"

    if mongo.enabled:
        try:
            await mongo.insert("market_quotes", document)
            result["mongodb"] = "stored"
        except PyMongoError:
            logger.exception("Could not persist broker quote history to MongoDB")
            result["mongodb"] = "error"
    else:
        result["mongodb"] = "not_configured"

    if redis.enabled:
        try:
            result["redis"] = "cached"
            await redis.set_json(
                cache_key,
                {"quote": record, "persistence": result},
                ttl_seconds=3,
            )
        except (RedisError, ValueError):
            logger.exception("Could not cache broker quote")
            result["redis"] = "error"
    else:
        result["redis"] = "not_configured"
    return result


async def _quote_response(request: Request, subject: str, record: dict, cache_key: str) -> dict:
    persistence = await _persist_quote(request, subject, record, cache_key)
    failed = any(
        value in {"error", "not_configured", "partial", "degraded", "offline"}
        for value in persistence.values()
        if isinstance(value, str)
    ) or bool(persistence.get("postgres_replication", {}).get("degraded"))
    return {
        "success": True,
        "read_only": True,
        "quote": record,
        "persistence": persistence,
        "persistence_degraded": failed,
    }


@router.post("/vault/save")
async def save_broker_vault(
    payload: BrokerVaultSaveRequest,
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    try:
        vault_payload = dict(payload.payload)
        if payload.broker == "COINDCX":
            settings = get_settings()
            stored_credentials = {}
            if vault_payload.pop("use_env_fallback", False):
                stored_vault = await _get_broker_vault(request, subject, "COINDCX")
                if stored_vault:
                    try:
                        stored_credentials = ast.literal_eval(
                            decrypt_broker_session(stored_vault.encrypted_payload)
                        )
                    except (SyntaxError, ValueError, RuntimeError) as exc:
                        logger.warning("Stored CoinDCX credentials could not be decrypted")
                        raise HTTPException(
                            status_code=503,
                            detail="Stored CoinDCX credentials are invalid",
                        ) from exc
                    if not isinstance(stored_credentials, dict):
                        raise HTTPException(
                            status_code=503,
                            detail="Stored CoinDCX credentials are invalid",
                        )
            api_key = str(
                vault_payload.get("coindcxKey")
                or stored_credentials.get("coindcxKey")
                or settings.coindcx_api_key
            ).strip()
            api_secret = str(
                vault_payload.get("coindcxSecret")
                or stored_credentials.get("coindcxSecret")
                or settings.coindcx_api_secret
            ).strip()
            if not api_key:
                raise HTTPException(status_code=400, detail="Missing COINDCX_API_KEY")
            if not api_secret:
                raise HTTPException(status_code=400, detail="Missing COINDCX_API_SECRET")
            adapter = CoinDCXAdapter(api_key=api_key, api_secret=api_secret)
            balance = await adapter.get_balance()
            if balance.get("linked") is not True:
                raise HTTPException(status_code=502, detail="CoinDCX wallet balance verification failed")
            vault_payload = {"coindcxKey": api_key, "coindcxSecret": api_secret}
        encrypted = encrypt_broker_session(str(vault_payload))
        persistence = await _store_broker_vault(
            request, subject, payload.broker, encrypted
        )
        if payload.broker == "COINDCX":
            adapters = getattr(request.app.state, "coindcx_adapters", None)
            if adapters is not None:
                previous = adapters.pop(subject, None)
                if previous:
                    await previous.stop_watchdog()
        return {
            "success": True,
            "linked": True,
            "broker": payload.broker,
            "persistence": {"health": persistence},
            **({"balance": balance, "verified": True} if payload.broker == "COINDCX" else {}),
        }
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        reason = exc.response.reason_phrase or "Unknown error"
        detail = f"CoinDCX API rejected wallet verification: HTTP {exc.response.status_code} {reason}"
        raise HTTPException(status_code=502, detail=detail) from exc
    except httpx.HTTPError as exc:
        logger.warning("CoinDCX wallet verification transport failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=f"CoinDCX API request failed: {type(exc).__name__}") from exc
    except ValueError as exc:
        status_code = 502 if payload.broker == "COINDCX" else 400
        detail = str(exc) if payload.broker == "COINDCX" else "Invalid vault payload"
        raise HTTPException(status_code=status_code, detail=detail) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (SQLAlchemyError, PyMongoError, OSError, TimeoutError) as exc:
        logger.exception("Broker vault save failed")
        raise HTTPException(status_code=503, detail="Could not save broker vault") from exc


@router.get("/vault/status")
async def get_broker_vault_status(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    shoonya_vault = await _get_broker_vault(request, subject, "SHOONYA")
    coindcx_vault = await _get_broker_vault(request, subject, "COINDCX")
    return {
        "success": True,
        "vaults": [
            BrokerVaultStatusResponse(
                broker="SHOONYA",
                linked=shoonya_vault is not None,
                status=shoonya_vault.status if shoonya_vault else "empty",
                updated_at=shoonya_vault.updated_at.isoformat() if shoonya_vault and shoonya_vault.updated_at else None,
            ).model_dump(),
            BrokerVaultStatusResponse(
                broker="COINDCX",
                linked=coindcx_vault is not None,
                status=coindcx_vault.status if coindcx_vault else "empty",
                updated_at=coindcx_vault.updated_at.isoformat() if coindcx_vault and coindcx_vault.updated_at else None,
            ).model_dump(),
        ],
    }


@router.post("/vault/delete")
async def delete_broker_vault(
    request: Request,
    subject: str = Depends(current_subject),
    broker: str = ...,
) -> dict:
    await _require_approved_broker_user(request, subject)
    if broker not in {"SHOONYA", "COINDCX"}:
        raise HTTPException(status_code=400, detail="Invalid broker")
    if broker == "SHOONYA":
        redis = request.app.state.redis
        if redis.enabled:
            try:
                await redis.delete(f"broker:session:shoonya:{subject}")
            except RedisError as exc:
                logger.warning("Could not clear Shoonya Redis cache: %s", type(exc).__name__)
        _memory_shoonya_sessions(request).pop(subject, None)
        price_feed_manager = getattr(request.app.state, "price_feed_manager", None)
        if price_feed_manager is not None:
            price_feed_manager.clear_shoonya_session(subject)
    await _delete_broker_vault(request, subject, broker)
    if broker == "COINDCX":
        adapters = getattr(request.app.state, "coindcx_adapters", None)
        adapter = adapters.pop(subject, None) if adapters is not None else None
        if adapter:
            await adapter.stop_watchdog()
    return {"success": True, "broker": broker}


@router.post("/shoonya/auto-login")
async def shoonya_auto_login(
    request: Request,
    body: ShoonyaAutoLoginRequest | None = None,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)

    vault = await _get_broker_vault(request, subject, "SHOONYA")
    persist_vault = True
    if vault:
        try:
            decrypted = decrypt_broker_session(vault.encrypted_payload)
            vault_data = ast.literal_eval(decrypted) if isinstance(decrypted, str) else decrypted
        except (SyntaxError, ValueError, TypeError) as exc:
            raise HTTPException(status_code=500, detail="Failed to decrypt vault") from exc
        if not isinstance(vault_data, dict):
            raise HTTPException(status_code=500, detail="Stored Shoonya vault is invalid")
    else:
        vault_data = {}

    settings = get_settings()
    supplied_factor2 = (body.factor2 or "").strip() if body else ""
    direct_factor2 = (
        supplied_factor2.upper()
        if re.fullmatch(r"\d{6}", supplied_factor2)
        or re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", supplied_factor2.upper())
        else None
    )
    factor2_secret = (
        supplied_factor2
        if supplied_factor2 and direct_factor2 is None
        else vault_data.get("shoonyaFactor2") or settings.shoonya_totp_secret
    )
    vault_data = {
        **vault_data,
        "shoonyaUid": (
            body.uid.strip().upper()
            if body and body.uid
            else vault_data.get("shoonyaUid") or settings.shoonya_user_id
        ),
        "shoonyaPwd": (
            body.password
            if body and body.password
            else vault_data.get("shoonyaPwd") or settings.shoonya_password
        ),
        "shoonyaFactor2": factor2_secret,
        "shoonyaVendorCode": (
            body.vendorCode.strip().upper()
            if body and body.vendorCode
            else vault_data.get("shoonyaVendorCode") or settings.shoonya_vendor_code
        ),
        "shoonyaApiKey": (
            body.apiKey.strip()
            if body and body.apiKey
            else vault_data.get("shoonyaApiKey") or settings.shoonya_api_key
        ),
        "shoonyaToken": vault_data.get("shoonyaToken") or "",
    }
    missing = []
    for field, name in (
        ("shoonyaUid", "SHOONYA_USER_ID"),
        ("shoonyaPwd", "SHOONYA_PASSWORD"),
        ("shoonyaApiKey", "SHOONYA_API_KEY"),
    ):
        if not vault_data.get(field):
            missing.append(name)
    if not direct_factor2 and not factor2_secret:
        missing.append("SHOONYA_TOTP_SECRET (or 6-digit OTP/PAN)")
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing Shoonya credential: {', '.join(missing)}")

    if body and (body.uid or body.password or body.factor2 or body.apiKey):
        try:
            encrypted = encrypt_broker_session(str(vault_data))
            await _store_broker_vault(request, subject, "SHOONYA", encrypted)
        except (RuntimeError, ValueError, SQLAlchemyError, PyMongoError, OSError, TimeoutError) as exc:
            logger.exception("Shoonya credentials could not be persisted")
            raise HTTPException(status_code=503, detail="Could not persist Shoonya credentials") from exc

    redis = request.app.state.redis
    adapter = ShoonyaAdapter(
        redis=redis,
        user_id=vault_data.get("shoonyaUid") or None,
        password=vault_data.get("shoonyaPwd") or None,
        totp_secret=vault_data.get("shoonyaFactor2") or None,
        factor2=direct_factor2,
        vendor_code=vault_data.get("shoonyaVendorCode") or None,
        api_key=vault_data.get("shoonyaApiKey") or None,
        session_token=vault_data.get("shoonyaToken") or None,
    )
    try:
        data = await adapter.login()
        if not adapter.session_token:
            raise RuntimeError("Shoonya did not issue a session token")
        # Update vault with session token
        if persist_vault and vault_data.get("shoonyaToken") != adapter.session_token:
            vault_data["shoonyaToken"] = adapter.session_token
            try:
                encrypted = encrypt_broker_session(str(vault_data))
                await _store_broker_vault(request, subject, "SHOONYA", encrypted)
            except (RuntimeError, ValueError, SQLAlchemyError, PyMongoError, OSError, TimeoutError) as exc:
                logger.exception("Authenticated Shoonya token vault update failed")
                raise HTTPException(status_code=503, detail="Could not persist Shoonya session") from exc
        await _cache_shoonya_session(request, subject, adapter)
        # Set Shoonya session in price feed manager for 1s polling
        if hasattr(request.app.state, "price_feed_manager"):
            request.app.state.price_feed_manager.set_shoonya_session(adapter.user_id, adapter.session_token)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("Shoonya auto-login transport failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Shoonya login request failed") from exc
    return {
        "success": True,
        "linked": True,
        "uname": str(data.get("uname") or adapter.user_id),
        "expiresInSeconds": 3600,
    }


async def _shoonya_adapter(request: Request, subject: str) -> ShoonyaAdapter:
    redis = request.app.state.redis
    database = request.app.state.database
    adapter = ShoonyaAdapter(redis=redis)
    try:
        vault = await _get_broker_vault(request, subject, "SHOONYA")
    except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
        logger.warning("Could not load Shoonya credentials from the user vault: %s", type(exc).__name__)
        vault = None
    if vault:
        try:
            vault_data = ast.literal_eval(decrypt_broker_session(vault.encrypted_payload))
        except (SyntaxError, ValueError, TypeError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail="Stored Shoonya credentials are invalid") from exc
        if not isinstance(vault_data, dict):
            raise HTTPException(status_code=503, detail="Stored Shoonya credentials are invalid")
        adapter = ShoonyaAdapter(
            redis=redis,
            user_id=vault_data.get("shoonyaUid") or None,
            password=vault_data.get("shoonyaPwd") or None,
            totp_secret=vault_data.get("shoonyaFactor2") or None,
            vendor_code=vault_data.get("shoonyaVendorCode") or None,
            api_key=vault_data.get("shoonyaApiKey") or None,
            session_token=vault_data.get("shoonyaToken") or None,
        )
    cached = None
    if redis.enabled:
        try:
            cached = await redis.get_json(f"broker:session:shoonya:{subject}")
        except (RedisError, ValueError) as exc:
            logger.warning("Shoonya Redis session read failed: %s", type(exc).__name__)
    cached = cached or _memory_shoonya_sessions(request).get(subject)
    if (
        isinstance(cached, dict)
        and cached.get("user_id") == adapter.user_id
        and isinstance(cached.get("session_token"), str)
    ):
        try:
            adapter.session_token = (
                _decrypt_broker_session(cached["session_token"])
                if cached.get("encrypted", True)
                else cached["session_token"]
            )
        except (ValueError, RuntimeError) as exc:
            logger.warning("Cached Shoonya session could not be decrypted: %s", type(exc).__name__)
    return adapter


def _encrypt_broker_session(token: str) -> str:
    return encrypt_broker_session(token)


def _decrypt_broker_session(value: str) -> str:
    return decrypt_broker_session(value)


async def _cache_shoonya_session(request: Request, subject: str, adapter: ShoonyaAdapter) -> None:
    redis = request.app.state.redis
    if not adapter.session_token:
        return
    try:
        encrypted_token = _encrypt_broker_session(adapter.session_token)
        encrypted = True
    except RuntimeError as exc:
        logger.warning("Shoonya session encryption unavailable; retaining it only in process memory: %s", type(exc).__name__)
        encrypted_token = adapter.session_token
        encrypted = False
    record = {
        "user_id": adapter.user_id,
        "session_token": encrypted_token,
        "encrypted": encrypted,
    }
    _memory_shoonya_sessions(request)[subject] = record
    if not redis.enabled:
        return
    try:
        await redis.set_json(f"broker:session:shoonya:{subject}", record, ttl_seconds=3600)
    except (RedisError, ValueError, RuntimeError) as exc:
        logger.warning("Could not cache Shoonya session: %s", type(exc).__name__)


async def _require_approved_broker_user(request: Request, subject: str) -> None:
    claims = getattr(request.state, "auth_claims", {})
    if subject == "master-terminal" and claims.get("role") == "master":
        return
    database = request.app.state.database
    if not database.enabled:
        raise HTTPException(status_code=503, detail="Broker account status unavailable")
    try:
        user = await database.get_app_user(subject)
    except (SQLAlchemyError, RuntimeError, OSError, TimeoutError) as exc:
        logger.warning("Broker account status lookup failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Broker account status unavailable") from exc
    if not user or not user.is_active:
        raise HTTPException(status_code=403, detail="An active user account is required")
    if get_settings().skip_broker_kyc:
        return
    if user.kyc_status not in {"APPROVED", "VERIFIED_COMPLIANT"}:
        raise HTTPException(status_code=403, detail="KYC approval is required for broker login")


@router.post("/shoonya/login")
async def login_shoonya(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    redis = request.app.state.redis
    adapter = ShoonyaAdapter(redis=redis)
    try:
        data = await adapter.login()
        if not adapter.session_token:
            raise RuntimeError("Shoonya did not issue a session token")
        await _cache_shoonya_session(request, subject, adapter)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("Shoonya login transport failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Shoonya login request failed") from exc
    return {
        "success": True,
        "linked": True,
        "uname": str(data.get("uname") or adapter.user_id),
        "expiresInSeconds": 3600,
    }


@router.post("/coindcx/login")
async def login_coindcx(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    try:
        adapter = await _coindcx_adapter(request, subject)
        result = await adapter.login()
        persistence = await _persist_positions(
            request,
            subject,
            "COINDCX",
            result["positions"],
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("CoinDCX login probe failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="CoinDCX authentication probe failed") from exc
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.exception("CoinDCX position snapshot could not be persisted")
        raise HTTPException(status_code=503, detail="CoinDCX position synchronization failed") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="CoinDCX returned an invalid authentication response") from exc
    position_sync_success = persistence.get("postgres", {}).get("health") == "healthy"
    if not position_sync_success:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "CoinDCX linked, but the position snapshot was not fully synchronized",
                "persistence": persistence,
            },
        )
    return {
        "success": True,
        "linked": result["linked"],
        "positionsCount": result["positions_count"],
        "positions": [_normalize_position(row, "COINDCX") for row in result["positions"]],
        "positionsSynced": position_sync_success,
        "positionSyncStatus": "succeeded" if position_sync_success else "degraded",
        "persistence": persistence,
    }


@router.post("/test/shoonya/quote")
async def test_shoonya_quote(
    payload: ShoonyaQuoteRequest,
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    cache_key = f"quote:shoonya:{payload.exchange}:{payload.symbol}"
    cached = await _cached_quote(request, cache_key)
    if cached:
        return {
            "success": True,
            "read_only": True,
            "quote": cached["quote"],
            "persistence": {**cached["persistence"], "redis": "cache_hit"},
            "persistence_degraded": any(
                value in {"error", "not_configured", "partial", "degraded", "offline"}
                for value in cached["persistence"].values()
                if isinstance(value, str)
            ) or bool(cached["persistence"].get("postgres_replication", {}).get("degraded")),
        }

    try:
        adapter = await _shoonya_adapter(request, subject)
        quote = await adapter.get_quote(payload.symbol, payload.exchange)
        await _cache_shoonya_session(request, subject, adapter)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RedisError as exc:
        logger.warning("Shoonya session cache unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Shoonya session cache unavailable") from exc
    except httpx.HTTPError as exc:
        logger.warning("Shoonya quote request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Shoonya quote request failed") from exc
    except (TypeError, ValueError) as exc:
        logger.warning("Shoonya quote response was invalid")
        raise HTTPException(status_code=502, detail="Shoonya returned an invalid quote response") from exc
    if quote is None:
        raise HTTPException(status_code=404, detail="Shoonya returned no quote for this exchange and instrument token")
    record = _quote_dict(quote, payload.symbol)
    return await _quote_response(request, subject, record, cache_key)


@router.post("/test/coindcx/quote")
async def test_coindcx_quote(
    payload: CoinDCXQuoteRequest,
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    normalized = payload.symbol.upper()
    if not re.fullmatch(r"(?:[A-Z0-9]+USDT|B-[A-Z0-9]+_USDT)", normalized):
        raise HTTPException(status_code=422, detail="Use a CoinDCX futures pair such as BTCUSDT")
    cache_key = f"quote:coindcx:{normalized}"
    cached = await _cached_quote(request, cache_key)
    if cached:
        return {
            "success": True,
            "read_only": True,
            "quote": cached["quote"],
            "persistence": {**cached["persistence"], "redis": "cache_hit"},
            "persistence_degraded": any(
                value in {"error", "not_configured", "partial", "degraded", "offline"}
                for value in cached["persistence"].values()
                if isinstance(value, str)
            ) or bool(cached["persistence"].get("postgres_replication", {}).get("degraded")),
        }

    try:
        adapter = await _coindcx_adapter(request, subject)
        quote = await adapter.get_quote(normalized)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("CoinDCX quote request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="CoinDCX quote request failed") from exc
    except (TypeError, ValueError) as exc:
        logger.warning("CoinDCX quote response was invalid")
        raise HTTPException(status_code=502, detail="CoinDCX returned an invalid quote response") from exc
    if quote is None:
        raise HTTPException(status_code=404, detail="CoinDCX returned no quote for this futures pair")
    record = _quote_dict(quote, normalized)
    return await _quote_response(request, subject, record, cache_key)


@router.get("/test/shoonya/positions")
async def test_shoonya_positions(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    try:
        adapter = await _shoonya_adapter(request, subject)
        rows = await adapter.get_positions()
        await _cache_shoonya_session(request, subject, adapter)
        positions = [_normalize_position(row, "SHOONYA") for row in rows]
        persistence = await _persist_positions(request, subject, "SHOONYA", rows)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("Shoonya positions request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Shoonya positions request failed") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Shoonya returned invalid positions data") from exc
    return {
        "success": True,
        "read_only": True,
        "positions": positions,
        "persistence": persistence,
        "persistence_degraded": is_persistence_degraded(persistence),
    }


@router.get("/test/coindcx/positions")
async def test_coindcx_positions(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    try:
        adapter = await _coindcx_adapter(request, subject)
        rows = await adapter.get_positions()
        positions = [_normalize_position(row, "COINDCX") for row in rows]
        persistence = await _persist_positions(request, subject, "COINDCX", rows)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("CoinDCX positions request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="CoinDCX positions request failed") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="CoinDCX returned invalid positions data") from exc
    return {
        "success": True,
        "read_only": True,
        "positions": positions,
        "persistence": persistence,
        "persistence_degraded": is_persistence_degraded(persistence),
    }


@router.get("/balance/shoonya")
async def get_shoonya_balance(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    redis = request.app.state.redis
    if not redis.enabled:
        raise HTTPException(status_code=503, detail="Broker session storage unavailable")
    try:
        adapter = await _shoonya_adapter(request, subject)
        balance = await adapter.get_balance()
        await _cache_shoonya_session(request, subject, adapter)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("Shoonya balance request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Shoonya balance request failed") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Shoonya returned invalid balance data") from exc
    except RedisError as exc:
        logger.warning("Shoonya session cache unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Shoonya session cache unavailable") from exc
    return {
        "success": True,
        "read_only": True,
        "balance": balance,
    }


@router.get("/balance/coindcx")
async def get_coindcx_balance(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    try:
        adapter = await _coindcx_adapter(request, subject)
        balance = await adapter.get_balance()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.warning("CoinDCX balance request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="CoinDCX balance request failed") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="CoinDCX returned invalid balance data") from exc
    return {
        "success": True,
        "read_only": True,
        "balance": balance,
    }


@router.get("/positions")
async def broker_positions(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    database = request.app.state.database
    if not database.enabled:
        raise HTTPException(status_code=503, detail="Broker position storage is unavailable")

    positions = []
    for broker in ("SHOONYA", "COINDCX"):
        try:
            vault = await database.get_broker_vault(subject, broker)
        except (SQLAlchemyError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail="Broker vault lookup failed") from exc
        if not vault:
            continue
        try:
            if broker == "SHOONYA":
                adapter = await _shoonya_adapter(request, subject)
                rows = await adapter.get_positions()
                await _cache_shoonya_session(request, subject, adapter)
            else:
                adapter = await _coindcx_adapter(request, subject)
                rows = await adapter.get_positions()
            persistence = await _persist_positions(request, subject, broker, rows)
            if persistence.get("postgres", {}).get("health") not in {"healthy", "not_configured"}:
                raise RuntimeError(f"{broker} position snapshot persistence is incomplete")
        except HTTPException:
            raise
        except (RuntimeError, ValueError, TypeError, httpx.HTTPError, SQLAlchemyError) as exc:
            logger.exception("%s position synchronization failed", broker)
            raise HTTPException(status_code=502, detail=f"{broker} positions are unavailable") from exc

        for index, row in enumerate(rows):
            normalized = _normalize_position(row, broker)
            signed_quantity = normalized["quantity"] * (
                -1 if normalized["side"] == "SHORT" else 1
            )
            token = str(row.get("token") or row.get("instrument_token") or "")
            tsym = str(row.get("tsym") or row.get("pair") or row.get("symbol") or token)
            positions.append({
                "id": f"{broker}:{token or tsym}:{index}",
                "broker": broker,
                "symbol": normalized["symbol"],
                "exchange": normalized["exchange"],
                "tsym": tsym,
                "token": token,
                "qty": signed_quantity,
                "avgPrice": normalized["average_price"] or 0,
                "upnl": normalized["unrealized_pnl"],
                "rpnl": normalized["realized_pnl"],
                "quoteCurrency": "USDT" if broker == "COINDCX" else "INR",
                "source": "BROKER_READ_ONLY",
            })
    return {"success": True, "positions": positions, "read_only": True}


@router.get("/holdings")
async def broker_holdings(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    database = request.app.state.database
    if not database.enabled:
        raise HTTPException(status_code=503, detail="Broker vault storage is unavailable")
    vault = await database.get_broker_vault(subject, "SHOONYA")
    shoonya_holdings = []
    if vault:
        try:
            adapter = await _shoonya_adapter(request, subject)
            rows = await adapter.get_holdings()
            await _cache_shoonya_session(request, subject, adapter)
        except (RuntimeError, ValueError, httpx.HTTPError, SQLAlchemyError) as exc:
            raise HTTPException(status_code=502, detail="Shoonya holdings are unavailable") from exc
        for row in rows:
            try:
                quantity = float(row.get("holdqty", row.get("quantity", 0)) or 0)
                average = float(row.get("upldprc", row.get("average_price", 0)) or 0)
                price = float(row.get("lp", row.get("last_price", average)) or average)
            except (TypeError, ValueError, OverflowError) as exc:
                raise HTTPException(status_code=502, detail="Shoonya returned invalid holdings") from exc
            if not all(math.isfinite(value) for value in (quantity, average, price)):
                raise HTTPException(status_code=502, detail="Shoonya returned invalid holdings")
            symbol = str(row.get("tsym") or row.get("symbol") or "")
            shoonya_holdings.append({
                "symbol": symbol,
                "qty": quantity,
                "avgPrice": average,
                "currentVal": price * quantity,
                "totalReturnVal": (price - average) * quantity,
            })
    coindcx_vault = await database.get_broker_vault(subject, "COINDCX")
    return {
        "success": True,
        "shoonya": shoonya_holdings,
        "coindcx": [],
        "coindcx_supported": False,
        "read_only": True,
        "note": "CoinDCX futures positions are exposed separately from spot holdings",
        "coindcx_linked": coindcx_vault is not None,
    }


@router.get("/orders")
async def broker_orders(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    database = request.app.state.database
    if not database.enabled:
        raise HTTPException(status_code=503, detail="Paper order ledger is unavailable")
    try:
        orders = await database.list_user_orders(subject)
    except (RuntimeError, SQLAlchemyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Paper order ledger is unavailable") from exc
    pending = []
    for order in orders:
        if order.state.upper() not in {"PENDING", "ACCEPTED", "OPEN", "UNKNOWN"}:
            continue
        pending.append({
            "id": order.client_order_id,
            "clientOrderId": order.client_order_id,
            "broker": "COINDCX" if order.exchange == "COINDCX" else "SHOONYA",
            "symbol": order.symbol,
            "side": order.side,
            "qty": float(order.quantity),
            "price": float(order.entry_price or 0),
            "status": order.state,
            "mode": order.mode,
        })
    return {"success": True, "pending": pending, "source": "PAPER_LEDGER"}


@router.get("/balances")
async def broker_balances(
    request: Request,
    subject: str = Depends(current_subject),
) -> dict:
    await _require_approved_broker_user(request, subject)
    shoonya_vault = await _get_broker_vault(request, subject, "SHOONYA")
    coindcx_vault = await _get_broker_vault(request, subject, "COINDCX")
    shoonya = {"linked": shoonya_vault is not None, "status": "UNAVAILABLE", "cash": 0}
    coindcx = {
        "linked": coindcx_vault is not None,
        "status": "UNAVAILABLE",
        "usdtBalance": 0,
        "inrBalance": 0,
    }
    if shoonya_vault:
        adapter = await _shoonya_adapter(request, subject)
        try:
            balance = await adapter.get_balance()
            shoonya.update(balance)
        except (RuntimeError, ValueError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=502, detail="Shoonya balance is unavailable") from exc
    if coindcx_vault:
        adapter = await _coindcx_adapter(request, subject)
        try:
            balance = await adapter.get_balance()
            coindcx.update({
                "status": "LIVE",
                "usdtBalance": (
                    float(balance.get("spot_wallet_usdt", 0) or 0)
                    + float(balance.get("futures_wallet_usdt", 0) or 0)
                ),
                "inrBalance": float(balance.get("inr_deposit", 0) or 0),
            })
        except (RuntimeError, ValueError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"success": True, "shoonya": shoonya, "coindcx": coindcx, "read_only": True}
