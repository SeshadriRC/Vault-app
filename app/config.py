import os
from dataclasses import dataclass
from pathlib import Path


def _read_optional_file(path_str: str) -> str:
    """Read trimmed content from a file path if present, returning empty string otherwise."""
    if not path_str:
        return ""
    file_path = Path(path_str)
    if file_path.is_file():
        return file_path.read_text(encoding="utf-8").strip()
    return ""


@dataclass(frozen=True)
class AppConfig:
    """Runtime configuration for Vault and target practice database."""

    app_name: str
    app_version: str
    environment: str
    vault_addr: str
    vault_namespace: str
    vault_auth_method: str
    vault_token: str
    vault_role_id: str
    vault_secret_id: str
    vault_k8s_role: str
    vault_k8s_mount: str
    vault_k8s_jwt_path: str
    vault_jwt_role: str
    vault_jwt_mount: str
    vault_jwt_token: str
    vault_kv_mount: str
    vault_secret_path: str
    vault_db_mount: str
    vault_db_role: str
    vault_transit_mount: str
    vault_transit_key: str
    vault_cacert: str
    vault_skip_verify: bool
    postgres_host: str
    postgres_port: int
    postgres_db: str


def load_config() -> AppConfig:
    """Load configuration from environment variables and optional mounted credential files."""
    role_id = os.getenv("VAULT_ROLE_ID", "").strip() or _read_optional_file(
        os.getenv("VAULT_ROLE_ID_FILE", "")
    )
    secret_id = os.getenv("VAULT_SECRET_ID", "").strip() or _read_optional_file(
        os.getenv("VAULT_SECRET_ID_FILE", "")
    )
    token = os.getenv("VAULT_TOKEN", "").strip() or _read_optional_file(
        os.getenv("VAULT_TOKEN_FILE", "")
    )
    jwt_token = os.getenv("VAULT_JWT_TOKEN", "").strip() or _read_optional_file(
        os.getenv("VAULT_JWT_FILE", "")
    )

    return AppConfig(
        app_name=os.getenv("APP_NAME", "vault-practice-app"),
        app_version=os.getenv("APP_VERSION", "1.0.0"),
        environment=os.getenv("DEPLOYMENT_ENVIRONMENT", "local"),
        vault_addr=os.getenv("VAULT_ADDR", "http://127.0.0.1:8200").rstrip("/"),
        vault_namespace=os.getenv("VAULT_NAMESPACE", "").strip(),
        vault_auth_method=os.getenv("VAULT_AUTH_METHOD", "approle").strip().lower(),
        vault_token=token,
        vault_role_id=role_id,
        vault_secret_id=secret_id,
        vault_k8s_role=os.getenv("VAULT_K8S_ROLE", "vault-app"),
        vault_k8s_mount=os.getenv("VAULT_K8S_MOUNT", "kubernetes"),
        vault_k8s_jwt_path=os.getenv(
            "VAULT_K8S_JWT_PATH",
            "/var/run/secrets/kubernetes.io/serviceaccount/token",
        ),
        vault_jwt_role=os.getenv("VAULT_JWT_ROLE", "gitlab-ci"),
        vault_jwt_mount=os.getenv("VAULT_JWT_MOUNT", "jwt"),
        vault_jwt_token=jwt_token,
        vault_kv_mount=os.getenv("VAULT_KV_MOUNT", "secret").strip("/"),
        vault_secret_path=os.getenv("VAULT_SECRET_PATH", "myapp").strip("/"),
        vault_db_mount=os.getenv("VAULT_DB_MOUNT", "database").strip("/"),
        vault_db_role=os.getenv("VAULT_DB_ROLE", "readonly-app"),
        vault_transit_mount=os.getenv("VAULT_TRANSIT_MOUNT", "transit").strip("/"),
        vault_transit_key=os.getenv("VAULT_TRANSIT_KEY", "app-data-key"),
        vault_cacert=os.getenv("VAULT_CACERT", "").strip(),
        vault_skip_verify=os.getenv("VAULT_SKIP_VERIFY", "false").lower() == "true",
        postgres_host=os.getenv("POSTGRES_HOST", "postgres"),
        postgres_port=int(os.getenv("POSTGRES_PORT", "5432")),
        postgres_db=os.getenv("POSTGRES_DB", "appdb"),
    )


def mask_value(value: object) -> str:
    """Return a non-sensitive masked representation of a secret value."""
    text = "" if value is None else str(value)
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return f"{text[:2]}{'*' * min(len(text) - 4, 8)}{text[-2:]}"


def mask_dict(data: dict, reveal: bool = False) -> dict:
    """Mask every value in a dictionary unless reveal=True is explicitly requested."""
    if reveal:
        return dict(data)
    return {k: mask_value(v) for k, v in data.items()}
