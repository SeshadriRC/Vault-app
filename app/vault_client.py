import base64
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import hvac
from hvac.exceptions import VaultError

from config import AppConfig


class VaultServiceError(Exception):
    """Raised when Vault authentication or API operations fail."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class VaultManager:
    """Thread-safe HashiCorp Vault client supporting Token, AppRole, Kubernetes, and JWT auth."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._token_expires_at: float = 0.0
        self._client = self._build_client()

    def _build_client(self, token: Optional[str] = None) -> hvac.Client:
        verify: Any = not self.config.vault_skip_verify
        if not self.config.vault_skip_verify and self.config.vault_cacert:
            verify = self.config.vault_cacert

        kwargs: Dict[str, Any] = {
            "url": self.config.vault_addr,
            "verify": verify,
            "timeout": 5,
        }
        if self.config.vault_namespace:
            kwargs["namespace"] = self.config.vault_namespace
        if token:
            kwargs["token"] = token
        return hvac.Client(**kwargs)

    def _authenticate_locked(self) -> None:
        """Authenticate using the configured Vault auth method and cache token expiry."""
        method = self.config.vault_auth_method

        # Refresh file-backed credentials in case vault-init finished after container startup
        role_id = self.config.vault_role_id
        secret_id = self.config.vault_secret_id
        if method == "approle" and (not role_id or not secret_id):
            from config import load_config

            refreshed = load_config()
            role_id = refreshed.vault_role_id
            secret_id = refreshed.vault_secret_id

        if method == "token":
            if not self.config.vault_token:
                raise VaultServiceError(
                    "VAULT_AUTH_METHOD=token requires VAULT_TOKEN or VAULT_TOKEN_FILE.",
                    status_code=503,
                )
            self._client.token = self.config.vault_token
            self._token_expires_at = time.monotonic() + 300
            return

        if method == "approle":
            if not role_id or not secret_id:
                raise VaultServiceError(
                    "VAULT_AUTH_METHOD=approle requires VAULT_ROLE_ID and VAULT_SECRET_ID.",
                    status_code=503,
                )
            resp = self._client.auth.approle.login(
                role_id=role_id,
                secret_id=secret_id,
                use_token=True,
            )
            lease_duration = int(resp.get("auth", {}).get("lease_duration", 300) or 300)
            self._token_expires_at = time.monotonic() + max(lease_duration - 30, 15)
            return

        if method == "kubernetes":
            jwt_path = Path(self.config.vault_k8s_jwt_path)
            if not jwt_path.is_file():
                raise VaultServiceError(
                    f"Kubernetes ServiceAccount JWT not found at {jwt_path}.",
                    status_code=503,
                )
            jwt = jwt_path.read_text(encoding="utf-8").strip()
            resp = self._client.auth.kubernetes.login(
                role=self.config.vault_k8s_role,
                jwt=jwt,
                mount_point=self.config.vault_k8s_mount,
                use_token=True,
            )
            lease_duration = int(resp.get("auth", {}).get("lease_duration", 300) or 300)
            self._token_expires_at = time.monotonic() + max(lease_duration - 30, 15)
            return

        if method == "jwt":
            if not self.config.vault_jwt_token:
                raise VaultServiceError(
                    "VAULT_AUTH_METHOD=jwt requires VAULT_JWT_TOKEN or VAULT_JWT_FILE.",
                    status_code=503,
                )
            resp = self._client.auth.jwt.jwt_login(
                role=self.config.vault_jwt_role,
                jwt=self.config.vault_jwt_token,
                path=self.config.vault_jwt_mount,
                use_token=True,
            )
            lease_duration = int(resp.get("auth", {}).get("lease_duration", 300) or 300)
            self._token_expires_at = time.monotonic() + max(lease_duration - 30, 15)
            return

        raise VaultServiceError(f"Unsupported VAULT_AUTH_METHOD: {method}", status_code=400)

    def _get_client(self, force_reauth: bool = False) -> hvac.Client:
        with self._lock:
            now = time.monotonic()
            if force_reauth or not self._client.token or now >= self._token_expires_at:
                try:
                    self._authenticate_locked()
                except VaultServiceError:
                    raise
                except VaultError as exc:
                    raise VaultServiceError(f"Vault authentication failed: {exc}", status_code=503) from exc
                except Exception as exc:
                    raise VaultServiceError(f"Unable to reach Vault at {self.config.vault_addr}: {exc}", status_code=503) from exc
            return self._client

    def health_status(self) -> Dict[str, Any]:
        """Inspect Vault sys/health and current client token metadata."""
        try:
            health = self._client.sys.read_health_status(method="GET")
            # hvac may return a requests.Response when status code != 200 (e.g. standby/sealed)
            if hasattr(health, "json"):
                health_data = health.json()
            else:
                health_data = health
        except Exception as exc:
            return {
                "reachable": False,
                "vault_addr": self.config.vault_addr,
                "auth_method": self.config.vault_auth_method,
                "authenticated": False,
                "error": str(exc),
            }

        token_info: Dict[str, Any] = {}
        authenticated = False
        auth_error: Optional[str] = None
        try:
            client = self._get_client()
            lookup = client.auth.token.lookup_self()
            data = lookup.get("data", {})
            authenticated = True
            token_info = {
                "display_name": data.get("display_name"),
                "policies": data.get("policies", []),
                "ttl_seconds": data.get("ttl"),
                "renewable": data.get("renewable"),
                "accessor": data.get("accessor"),
            }
        except VaultServiceError as exc:
            auth_error = str(exc)
        except Exception as exc:
            auth_error = f"Token lookup failed: {exc}"

        return {
            "reachable": True,
            "initialized": bool(health_data.get("initialized", False)),
            "sealed": bool(health_data.get("sealed", True)),
            "standby": bool(health_data.get("standby", False)),
            "version": health_data.get("version"),
            "cluster_name": health_data.get("cluster_name"),
            "vault_addr": self.config.vault_addr,
            "auth_method": self.config.vault_auth_method,
            "authenticated": authenticated,
            "token": token_info,
            "auth_error": auth_error,
        }

    def read_kv_secret(self, path: Optional[str] = None, version: Optional[int] = None) -> Dict[str, Any]:
        target_path = (path or self.config.vault_secret_path).strip("/")
        client = self._get_client()
        try:
            resp = client.secrets.kv.v2.read_secret_version(
                path=target_path,
                version=version,
                mount_point=self.config.vault_kv_mount,
                raise_on_deleted_version=False,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Failed reading KV secret '{self.config.vault_kv_mount}/{target_path}': {exc}") from exc

        payload = resp.get("data", {})
        return {
            "mount": self.config.vault_kv_mount,
            "path": target_path,
            "data": payload.get("data", {}),
            "metadata": payload.get("metadata", {}),
        }

    def write_kv_secret(self, data: Dict[str, Any], path: Optional[str] = None) -> Dict[str, Any]:
        target_path = (path or self.config.vault_secret_path).strip("/")
        client = self._get_client()
        try:
            resp = client.secrets.kv.v2.create_or_update_secret(
                path=target_path,
                secret=data,
                mount_point=self.config.vault_kv_mount,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Failed writing KV secret '{self.config.vault_kv_mount}/{target_path}': {exc}") from exc

        return {
            "mount": self.config.vault_kv_mount,
            "path": target_path,
            "metadata": resp.get("data", {}),
        }

    def read_kv_metadata(self, path: Optional[str] = None) -> Dict[str, Any]:
        target_path = (path or self.config.vault_secret_path).strip("/")
        client = self._get_client()
        try:
            resp = client.secrets.kv.v2.read_secret_metadata(
                path=target_path,
                mount_point=self.config.vault_kv_mount,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Failed reading KV metadata '{self.config.vault_kv_mount}/{target_path}': {exc}") from exc
        return {
            "mount": self.config.vault_kv_mount,
            "path": target_path,
            "metadata": resp.get("data", {}),
        }

    def generate_db_credentials(self, role: Optional[str] = None) -> Dict[str, Any]:
        target_role = role or self.config.vault_db_role
        client = self._get_client()
        try:
            resp = client.secrets.database.generate_credentials(
                name=target_role,
                mount_point=self.config.vault_db_mount,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Failed generating dynamic DB creds for role '{target_role}': {exc}") from exc

        data = resp.get("data", {})
        return {
            "role": target_role,
            "mount": self.config.vault_db_mount,
            "lease_id": resp.get("lease_id"),
            "lease_duration": resp.get("lease_duration"),
            "renewable": resp.get("renewable"),
            "username": data.get("username"),
            "password": data.get("password"),
        }

    def renew_lease(self, lease_id: str, increment_seconds: int = 300) -> Dict[str, Any]:
        client = self._get_client()
        try:
            resp = client.sys.renew_lease(lease_id=lease_id, increment=increment_seconds)
        except VaultError as exc:
            raise VaultServiceError(f"Failed renewing lease '{lease_id}': {exc}") from exc
        return {
            "lease_id": resp.get("lease_id"),
            "lease_duration": resp.get("lease_duration"),
            "renewable": resp.get("renewable"),
        }

    def revoke_lease(self, lease_id: str) -> Dict[str, Any]:
        client = self._get_client()
        try:
            client.sys.revoke_lease(lease_id=lease_id)
        except VaultError as exc:
            raise VaultServiceError(f"Failed revoking lease '{lease_id}': {exc}") from exc
        return {"lease_id": lease_id, "revoked": True}

    def transit_encrypt(self, plaintext: str, key_name: Optional[str] = None) -> Dict[str, Any]:
        target_key = key_name or self.config.vault_transit_key
        client = self._get_client()
        encoded = base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
        try:
            resp = client.secrets.transit.encrypt_data(
                name=target_key,
                plaintext=encoded,
                mount_point=self.config.vault_transit_mount,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Transit encrypt failed for key '{target_key}': {exc}") from exc
        data = resp.get("data", {})
        return {
            "key": target_key,
            "ciphertext": data.get("ciphertext"),
            "key_version": data.get("key_version"),
        }

    def transit_decrypt(self, ciphertext: str, key_name: Optional[str] = None) -> Dict[str, Any]:
        target_key = key_name or self.config.vault_transit_key
        client = self._get_client()
        try:
            resp = client.secrets.transit.decrypt_data(
                name=target_key,
                ciphertext=ciphertext,
                mount_point=self.config.vault_transit_mount,
            )
            encoded = resp.get("data", {}).get("plaintext", "")
            decoded = base64.b64decode(encoded).decode("utf-8")
        except VaultError as exc:
            raise VaultServiceError(f"Transit decrypt failed for key '{target_key}': {exc}") from exc
        except Exception as exc:
            raise VaultServiceError(f"Failed decoding transit plaintext: {exc}", status_code=400) from exc
        return {
            "key": target_key,
            "plaintext": decoded,
        }

    def transit_rotate_key(self, key_name: Optional[str] = None) -> Dict[str, Any]:
        target_key = key_name or self.config.vault_transit_key
        client = self._get_client()
        try:
            client.secrets.transit.rotate_key(
                name=target_key,
                mount_point=self.config.vault_transit_mount,
            )
            info = client.secrets.transit.read_key(
                name=target_key,
                mount_point=self.config.vault_transit_mount,
            )
        except VaultError as exc:
            raise VaultServiceError(f"Transit key rotation failed for '{target_key}': {exc}") from exc
        data = info.get("data", {})
        return {
            "key": target_key,
            "latest_version": data.get("latest_version"),
            "min_decryption_version": data.get("min_decryption_version"),
        }
