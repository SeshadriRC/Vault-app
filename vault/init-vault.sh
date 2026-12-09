#!/bin/sh
set -eu

VAULT_ADDR="${VAULT_ADDR:-http://vault:8200}"
VAULT_TOKEN="${VAULT_TOKEN:-root}"
POSTGRES_HOST="${POSTGRES_HOST:-postgres}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_DB="${POSTGRES_DB:-appdb}"
POSTGRES_USER="${POSTGRES_USER:-vaultadmin}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-vaultadminpass}"
OUT_DIR="${OUT_DIR:-/vault-init}"

export VAULT_ADDR VAULT_TOKEN

log() {
  printf '[vault-init] %s\n' "$*"
}

log "Waiting for Vault at ${VAULT_ADDR}..."
i=0
until vault status >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -ge 30 ]; then
    echo "[vault-init] ERROR: Vault did not become ready in time" >&2
    exit 1
  fi
  sleep 1
done

log "Enabling secrets engines (kv-v2, database, transit) idempotently..."
if ! vault secrets list -format=json | grep -q '"secret/"'; then
  vault secrets enable -path=secret kv-v2
fi
if ! vault secrets list -format=json | grep -q '"database/"'; then
  vault secrets enable database
fi
if ! vault secrets list -format=json | grep -q '"transit/"'; then
  vault secrets enable transit
fi

log "Writing least-privilege policy 'vault-app-policy'..."
vault policy write vault-app-policy /vault-config/policies/vault-app-policy.hcl

log "Seeding KV v2 secret at secret/myapp (only if absent)..."
if ! vault kv get secret/myapp >/dev/null 2>&1; then
  vault kv put secret/myapp \
    username="admin" \
    password="lab-secret-change-me" \
    environment="docker-compose" \
    api_key="demo-api-key-12345"
fi

log "Configuring AppRole auth method and 'vault-app' role..."
if ! vault auth list -format=json | grep -q '"approle/"'; then
  vault auth enable approle
fi
vault write auth/approle/role/vault-app \
  token_policies="vault-app-policy" \
  token_ttl="15m" \
  token_max_ttl="1h" \
  secret_id_ttl="24h"

mkdir -p "${OUT_DIR}"
vault read -field=role_id auth/approle/role/vault-app/role-id > "${OUT_DIR}/role_id"
vault write -f -field=secret_id auth/approle/role/vault-app/secret-id > "${OUT_DIR}/secret_id"
chmod 0644 "${OUT_DIR}/role_id" "${OUT_DIR}/secret_id"

log "Configuring Transit encryption key 'app-data-key'..."
if ! vault read transit/keys/app-data-key >/dev/null 2>&1; then
  vault write -f transit/keys/app-data-key
fi

log "Configuring PostgreSQL dynamic credentials engine..."
i=0
until vault write database/config/practice-postgres \
  plugin_name=postgresql-database-plugin \
  allowed_roles="readonly-app" \
  connection_url="postgresql://{{username}}:{{password}}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}?sslmode=disable" \
  username="${POSTGRES_USER}" \
  password="${POSTGRES_PASSWORD}" >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -ge 30 ]; then
    echo "[vault-init] ERROR: Postgres connection configuration in Vault failed" >&2
    exit 1
  fi
  sleep 2
done

vault write database/roles/readonly-app \
  db_name=practice-postgres \
  creation_statements="CREATE ROLE \"{{name}}\" WITH LOGIN PASSWORD '{{password}}' VALID UNTIL '{{expiration}}'; GRANT SELECT ON ALL TABLES IN SCHEMA public TO \"{{name}}\";" \
  revocation_statements="REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM \"{{name}}\"; DROP ROLE IF EXISTS \"{{name}}\";" \
  default_ttl="2m" \
  max_ttl="10m"

log "Vault bootstrap complete."
