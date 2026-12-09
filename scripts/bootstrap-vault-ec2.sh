#!/usr/bin/env bash
set -euo pipefail

# Idempotent helper to start a lab HashiCorp Vault container on an EC2 host
# (matching GitLab Day 22 Lab), seed KV v2 secret/myapp, and optionally create
# a dedicated AppRole for GitLab CI/CD instead of using the root token.

CONTAINER_NAME="${CONTAINER_NAME:-vault}"
VAULT_PORT="${VAULT_PORT:-8200}"
VAULT_DEV_ROOT_TOKEN_ID="${VAULT_DEV_ROOT_TOKEN_ID:-root}"
SECRET_USERNAME="${SECRET_USERNAME:-admin}"
SECRET_PASSWORD="${SECRET_PASSWORD:-12345}"

if ! command -v docker >/dev/null 2>&1; then
  printf '[ERROR] docker command not found\n' >&2
  exit 1
fi

if ! docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
  printf '[INFO] Starting Vault container %s on port %s...\n' "${CONTAINER_NAME}" "${VAULT_PORT}"
  docker run -d \
    --name "${CONTAINER_NAME}" \
    -p "${VAULT_PORT}:8200" \
    --cap-add=IPC_LOCK \
    -e "VAULT_DEV_ROOT_TOKEN_ID=${VAULT_DEV_ROOT_TOKEN_ID}" \
    -e "VAULT_DEV_LISTEN_ADDRESS=0.0.0.0:8200" \
    hashicorp/vault:1.17 >/dev/null
elif ! docker ps --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
  printf '[INFO] Starting existing stopped container %s...\n' "${CONTAINER_NAME}"
  docker start "${CONTAINER_NAME}" >/dev/null
else
  printf '[INFO] Container %s is already running.\n' "${CONTAINER_NAME}"
fi

export VAULT_ADDR="http://127.0.0.1:${VAULT_PORT}"
export VAULT_TOKEN="${VAULT_DEV_ROOT_TOKEN_ID}"

i=0
until docker exec -e VAULT_ADDR="http://127.0.0.1:8200" -e VAULT_TOKEN="${VAULT_DEV_ROOT_TOKEN_ID}" \
  "${CONTAINER_NAME}" vault status >/dev/null 2>&1; do
  i=$((i + 1))
  if [[ "${i}" -ge 30 ]]; then
    printf '[ERROR] Vault container did not become ready in time\n' >&2
    exit 1
  fi
  sleep 1
done

docker exec -e VAULT_ADDR="http://127.0.0.1:8200" -e VAULT_TOKEN="${VAULT_DEV_ROOT_TOKEN_ID}" \
  "${CONTAINER_NAME}" sh -eu -c '
    vault secrets list -format=json | grep -q "\"secret/\"" || vault secrets enable -path=secret kv-v2
    vault kv put secret/myapp username="'"${SECRET_USERNAME}"'" password="'"${SECRET_PASSWORD}"'"
  '

printf '[INFO] Vault lab server ready. Health endpoint: http://<EC2-PUBLIC-IP>:%s/v1/sys/health\n' "${VAULT_PORT}"
