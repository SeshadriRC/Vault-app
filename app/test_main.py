from fastapi.testclient import TestClient

from main import app, get_vault_manager
from vault_client import VaultServiceError


class FakeVaultManager:
    def __init__(self, sealed: bool = False, authenticated: bool = True) -> None:
        self.sealed = sealed
        self.authenticated = authenticated
        self.last_written = None
        self.key_version = 1

    def health_status(self):
        return {
            "reachable": True,
            "initialized": True,
            "sealed": self.sealed,
            "standby": False,
            "version": "1.17.6",
            "cluster_name": "vault-practice-cluster",
            "vault_addr": "http://vault:8200",
            "auth_method": "approle",
            "authenticated": self.authenticated,
            "token": {"policies": ["default", "vault-app-policy"], "ttl_seconds": 300}
            if self.authenticated
            else {},
            "auth_error": None if self.authenticated else "missing approle secret",
        }

    def read_kv_secret(self, path=None, version=None):
        return {
            "mount": "secret",
            "path": path or "myapp",
            "data": {"username": "admin", "password": "supersecretpassword"},
            "metadata": {"version": version or 1},
        }

    def write_kv_secret(self, data, path=None):
        self.last_written = (path or "myapp", data)
        return {
            "mount": "secret",
            "path": path or "myapp",
            "metadata": {"version": 2},
        }

    def read_kv_metadata(self, path=None):
        return {
            "mount": "secret",
            "path": path or "myapp",
            "metadata": {"current_version": 2, "versions": {"1": {}, "2": {}}},
        }

    def generate_db_credentials(self, role=None):
        return {
            "role": role or "readonly-app",
            "mount": "database",
            "lease_id": "database/creds/readonly-app/test-lease-123",
            "lease_duration": 120,
            "renewable": True,
            "username": "v-approle-readonly-123",
            "password": "DynamicDbPassword!987",
        }

    def renew_lease(self, lease_id, increment_seconds=300):
        return {
            "lease_id": lease_id,
            "lease_duration": increment_seconds,
            "renewable": True,
        }

    def revoke_lease(self, lease_id):
        return {"lease_id": lease_id, "revoked": True}

    def transit_encrypt(self, plaintext, key_name=None):
        return {
            "key": key_name or "app-data-key",
            "ciphertext": f"vault:v{self.key_version}:ZW5jcnlwdGVk",
            "key_version": self.key_version,
        }

    def transit_decrypt(self, ciphertext, key_name=None):
        if not ciphertext.startswith("vault:v"):
            raise VaultServiceError("invalid ciphertext", status_code=400)
        return {
            "key": key_name or "app-data-key",
            "plaintext": "hello-vault",
        }

    def transit_rotate_key(self, key_name=None):
        self.key_version += 1
        return {
            "key": key_name or "app-data-key",
            "latest_version": self.key_version,
            "min_decryption_version": 1,
        }


def _client_with_fake(fake: FakeVaultManager) -> TestClient:
    app.dependency_overrides[get_vault_manager] = lambda: fake
    return TestClient(app)


def test_healthz_and_readyz_ready():
    client = _client_with_fake(FakeVaultManager())
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    app.dependency_overrides.clear()


def test_readyz_degraded_when_sealed():
    client = _client_with_fake(FakeVaultManager(sealed=True))
    ready = client.get("/readyz")
    assert ready.status_code == 503
    assert ready.json()["status"] == "degraded"
    app.dependency_overrides.clear()


def test_kv_read_masks_secrets_by_default_and_can_reveal():
    client = _client_with_fake(FakeVaultManager())
    masked = client.get("/api/kv/secret")
    assert masked.status_code == 200
    assert masked.json()["data"]["password"] != "supersecretpassword"
    assert "*" in masked.json()["data"]["password"]

    revealed = client.get("/api/kv/secret?reveal=true")
    assert revealed.status_code == 200
    assert revealed.json()["data"]["password"] == "supersecretpassword"
    app.dependency_overrides.clear()


def test_kv_write_and_history():
    fake = FakeVaultManager()
    client = _client_with_fake(fake)
    write_resp = client.post(
        "/api/kv/secret",
        json={"path": "myapp", "data": {"username": "admin", "password": "new"}},
    )
    assert write_resp.status_code == 200
    assert write_resp.json()["metadata"]["version"] == 2
    assert fake.last_written == ("myapp", {"username": "admin", "password": "new"})

    hist = client.get("/api/kv/history?path=myapp")
    assert hist.status_code == 200
    assert hist.json()["metadata"]["current_version"] == 2
    app.dependency_overrides.clear()


def test_dynamic_db_creds_masking_renew_and_revoke():
    client = _client_with_fake(FakeVaultManager())
    creds = client.post("/api/db/dynamic-creds")
    assert creds.status_code == 200
    body = creds.json()
    assert body["password_masked"] is True
    assert body["password"] != "DynamicDbPassword!987"

    renew = client.post(
        "/api/db/renew",
        json={"lease_id": body["lease_id"], "increment_seconds": 180},
    )
    assert renew.status_code == 200
    assert renew.json()["lease_duration"] == 180

    revoke = client.post("/api/db/revoke", json={"lease_id": body["lease_id"]})
    assert revoke.status_code == 200
    assert revoke.json()["revoked"] is True
    app.dependency_overrides.clear()


def test_transit_encrypt_decrypt_and_rotate():
    client = _client_with_fake(FakeVaultManager())
    enc = client.post("/api/transit/encrypt", json={"plaintext": "hello-vault"})
    assert enc.status_code == 200
    ct = enc.json()["ciphertext"]
    assert ct.startswith("vault:v1:")

    dec = client.post("/api/transit/decrypt", json={"ciphertext": ct})
    assert dec.status_code == 200
    assert dec.json()["plaintext"] == "hello-vault"

    rot = client.post("/api/transit/rotate")
    assert rot.status_code == 200
    assert rot.json()["latest_version"] == 2
    app.dependency_overrides.clear()
