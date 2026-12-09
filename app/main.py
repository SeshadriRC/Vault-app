import os
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import psycopg
from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from config import AppConfig, load_config, mask_dict, mask_value
from vault_client import VaultManager, VaultServiceError

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
START_TIME = time.monotonic()

_config = load_config()
_vault_manager = VaultManager(_config)
_audit_events: deque = deque(maxlen=50)


def get_config() -> AppConfig:
    return _config


def get_vault_manager() -> VaultManager:
    return _vault_manager


def _record_event(action: str, detail: str, status: str = "ok") -> None:
    _audit_events.appendleft(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "detail": detail,
            "status": status,
        }
    )


app = FastAPI(
    title="HashiCorp Vault Practice App",
    description="Interactive DevOps practice app for KV v2, AppRole, Dynamic DB Credentials, and Transit EaaS.",
    version=_config.app_version,
)


@app.exception_handler(VaultServiceError)
async def handle_vault_error(_request: Request, exc: VaultServiceError) -> JSONResponse:
    _record_event("vault_error", str(exc), status="error")
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


class KvSecretWriteRequest(BaseModel):
    path: Optional[str] = Field(default=None, description="Relative path inside KV v2 mount")
    data: Dict[str, Any] = Field(min_length=1, description="Key-value secret pairs to store")


class LeaseRequest(BaseModel):
    lease_id: str = Field(min_length=3)
    increment_seconds: int = Field(default=300, ge=30, le=3600)


class RevokeLeaseRequest(BaseModel):
    lease_id: str = Field(min_length=3)


class DbTestQueryRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class TransitEncryptRequest(BaseModel):
    plaintext: str = Field(min_length=1, max_length=4096)
    key_name: Optional[str] = None


class TransitDecryptRequest(BaseModel):
    ciphertext: str = Field(pattern=r"^vault:v\d+:.+$")
    key_name: Optional[str] = None


@app.get("/", include_in_schema=False)
def serve_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
def healthz(cfg: AppConfig = Depends(get_config)) -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": cfg.app_name,
        "version": cfg.app_version,
        "uptime_seconds": round(time.monotonic() - START_TIME, 2),
    }


@app.get("/readyz")
def readyz(vault: VaultManager = Depends(get_vault_manager)) -> JSONResponse:
    status = vault.health_status()
    ready = bool(status.get("reachable") and not status.get("sealed", True) and status.get("authenticated"))
    code = 200 if ready else 503
    return JSONResponse(
        status_code=code,
        content={
            "status": "ready" if ready else "degraded",
            "vault_reachable": status.get("reachable"),
            "vault_sealed": status.get("sealed"),
            "authenticated": status.get("authenticated"),
            "auth_error": status.get("auth_error"),
        },
    )


@app.get("/api/vault/status")
def vault_status(
    cfg: AppConfig = Depends(get_config),
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    status = vault.health_status()
    status["config"] = {
        "environment": cfg.environment,
        "kv_mount": cfg.vault_kv_mount,
        "secret_path": cfg.vault_secret_path,
        "db_mount": cfg.vault_db_mount,
        "db_role": cfg.vault_db_role,
        "transit_mount": cfg.vault_transit_mount,
        "transit_key": cfg.vault_transit_key,
    }
    status["recent_events"] = list(_audit_events)[:15]
    return status


@app.get("/api/kv/secret")
def get_kv_secret(
    path: Optional[str] = Query(default=None),
    version: Optional[int] = Query(default=None, ge=1),
    reveal: bool = Query(default=False, description="Set true to unmask secret values in lab UI"),
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.read_kv_secret(path=path, version=version)
    _record_event("kv_read", f"{result['mount']}/{result['path']} (reveal={reveal})")
    return {
        "mount": result["mount"],
        "path": result["path"],
        "revealed": reveal,
        "data": mask_dict(result["data"], reveal=reveal),
        "metadata": result["metadata"],
    }


@app.post("/api/kv/secret")
def put_kv_secret(
    payload: KvSecretWriteRequest,
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.write_kv_secret(data=payload.data, path=payload.path)
    _record_event(
        "kv_write",
        f"{result['mount']}/{result['path']} v{result['metadata'].get('version', '?')}",
    )
    return result


@app.get("/api/kv/history")
def get_kv_history(
    path: Optional[str] = Query(default=None),
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.read_kv_metadata(path=path)
    _record_event("kv_history", f"{result['mount']}/{result['path']}")
    return result


@app.post("/api/db/dynamic-creds")
def create_dynamic_db_creds(
    role: Optional[str] = Query(default=None),
    reveal: bool = Query(default=False),
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    creds = vault.generate_db_credentials(role=role)
    _record_event("db_creds_issued", f"role={creds['role']} user={creds['username']}")
    return {
        "role": creds["role"],
        "mount": creds["mount"],
        "lease_id": creds["lease_id"],
        "lease_duration": creds["lease_duration"],
        "renewable": creds["renewable"],
        "username": creds["username"],
        "password": creds["password"] if reveal else mask_value(creds["password"]),
        "password_masked": not reveal,
    }


@app.post("/api/db/renew")
def renew_db_lease(
    payload: LeaseRequest,
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.renew_lease(lease_id=payload.lease_id, increment_seconds=payload.increment_seconds)
    _record_event("lease_renewed", f"{payload.lease_id} (+{payload.increment_seconds}s)")
    return result


@app.post("/api/db/revoke")
def revoke_db_lease(
    payload: RevokeLeaseRequest,
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.revoke_lease(lease_id=payload.lease_id)
    _record_event("lease_revoked", payload.lease_id)
    return result


@app.post("/api/db/test-query")
def test_dynamic_db_query(
    payload: DbTestQueryRequest,
    cfg: AppConfig = Depends(get_config),
) -> JSONResponse:
    """Verify dynamic Vault Postgres credentials directly against PostgreSQL."""
    conn_str = (
        f"host={cfg.postgres_host} port={cfg.postgres_port} dbname={cfg.postgres_db} "
        f"user={payload.username} password={payload.password} connect_timeout=4"
    )
    try:
        with psycopg.connect(conn_str) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_user, current_database(), now()::text;")
                row = cur.fetchone()
        _record_event("db_query_ok", f"authenticated as {row[0]} on {row[1]}")
        return JSONResponse(
            status_code=200,
            content={
                "connected": True,
                "current_user": row[0],
                "database": row[1],
                "server_time": row[2],
            },
        )
    except Exception as exc:
        _record_event("db_query_failed", str(exc), status="error")
        return JSONResponse(
            status_code=503,
            content={
                "connected": False,
                "error": str(exc),
            },
        )


@app.post("/api/transit/encrypt")
def encrypt_with_transit(
    payload: TransitEncryptRequest,
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.transit_encrypt(plaintext=payload.plaintext, key_name=payload.key_name)
    _record_event("transit_encrypt", f"key={result['key']} v{result.get('key_version', '?')}")
    return result


@app.post("/api/transit/decrypt")
def decrypt_with_transit(
    payload: TransitDecryptRequest,
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.transit_decrypt(ciphertext=payload.ciphertext, key_name=payload.key_name)
    _record_event("transit_decrypt", f"key={result['key']}")
    return result


@app.post("/api/transit/rotate")
def rotate_transit_key(
    key_name: Optional[str] = Query(default=None),
    vault: VaultManager = Depends(get_vault_manager),
) -> Dict[str, Any]:
    result = vault.transit_rotate_key(key_name=key_name)
    _record_event("transit_rotate", f"key={result['key']} -> v{result.get('latest_version', '?')}")
    return result


@app.get("/api/env-compare")
def compare_injected_env() -> Dict[str, Any]:
    """Show whether Day-22 style dotenv/CI variables exist in runtime env, always masked."""
    tracked_keys = ("VAULT_ADDR", "VAULT_AUTH_METHOD", "DB_USER", "DB_PASS", "APP_API_KEY")
    summary = {}
    for key in tracked_keys:
        val = os.getenv(key)
        is_secret = key in ("DB_PASS", "APP_API_KEY")
        summary[key] = {
            "present": val is not None and val != "",
            "value": mask_value(val) if (val and is_secret) else (val or ""),
        }
    return {"runtime_env": summary}
