#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_FILE="${REPO_ROOT}/docker-compose.prod.yml"
KEYS_DIR="${REPO_ROOT}/.vault-prod-keys"
INIT_FILE="${KEYS_DIR}/init.json"
KEY_SHARES="${KEY_SHARES:-5}"
KEY_THRESHOLD="${KEY_THRESHOLD:-3}"

compose() {
  docker compose -f "${COMPOSE_FILE}" "$@"
}

log() {
  printf '[vault-prod] %s\n' "$*"
}

die() {
  printf '[vault-prod] ERROR: %s\n' "$*" >&2
  exit 1
}

require_init_file() {
  [[ -f "${INIT_FILE}" ]] || die "Init keys not found at ${INIT_FILE}. Run '$0 init' first."
}

json_field() {
  local expr="$1"
  python3 -c "import json,sys; data=json.load(sys.stdin); print(${expr})" < "${INIT_FILE}"
}

node_is_initialized() {
  local node="$1"
  local out
  out="$(compose exec -T "${node}" vault status -format=json 2>/dev/null || true)"
  python3 -c 'import json,sys
try:
    d=json.loads(sys.stdin.read())
    sys.exit(0 if d.get("initialized") else 1)
except Exception:
    sys.exit(1)' <<< "${out}"
}

node_is_sealed() {
  local node="$1"
  local out
  out="$(compose exec -T "${node}" vault status -format=json 2>/dev/null || true)"
  python3 -c 'import json,sys
try:
    d=json.loads(sys.stdin.read())
    sys.exit(0 if d.get("sealed", True) else 1)
except Exception:
    sys.exit(0)' <<< "${out}"
}

unseal_node() {
  local node="$1"
  require_init_file
  if ! node_is_sealed "${node}"; then
    log "${node} is already unsealed."
    return 0
  fi
  log "Unsealing ${node} (threshold ${KEY_THRESHOLD}/${KEY_SHARES})..."
  local i key
  for ((i = 0; i < KEY_THRESHOLD; i++)); do
    key="$(json_field "data['unseal_keys_b64'][${i}]")"
    compose exec -T "${node}" vault operator unseal "${key}" >/dev/null
  done
  log "${node} unsealed."
}

wait_for_lb_active() {
  log "Waiting for HAProxy (https://vault-lb:8200) to detect active leader..."
  local i=0
  until compose exec -T vault-1 sh -c 'VAULT_ADDR=https://vault-lb:8200 VAULT_CACERT=/vault/certs/ca.crt vault status >/dev/null 2>&1'; do
    i=$((i + 1))
    if ((i >= 30)); then
      die "HAProxy did not report an active unsealed Vault leader in time."
    fi
    sleep 1
  done
}

cmd_up() {
  "${SCRIPT_DIR}/gen-vault-certs.sh"
  log "Starting production Vault 3-node Raft cluster + HAProxy + Postgres + vault-app..."
  compose up -d --build
  log "Cluster containers are up. Run '$0 init' for first-time setup or '$0 unseal' after restarts."
}

cmd_init() {
  mkdir -p "${KEYS_DIR}"
  chmod 0700 "${KEYS_DIR}"

  if ! node_is_initialized vault-1; then
    log "Initializing Raft cluster on vault-1 (shares=${KEY_SHARES}, threshold=${KEY_THRESHOLD})..."
    compose exec -T vault-1 vault operator init \
      -key-shares="${KEY_SHARES}" \
      -key-threshold="${KEY_THRESHOLD}" \
      -format=json > "${INIT_FILE}"
    chmod 0600 "${INIT_FILE}"
    log "Saved unseal keys and root token to ${INIT_FILE} (chmod 0600, gitignored)."
  else
    log "vault-1 is already initialized."
    require_init_file
  fi

  unseal_node vault-1

  # Give retry_join a moment to join peers automatically; fall back to explicit join if still uninitialized
  sleep 3
  for node in vault-2 vault-3; do
    if ! node_is_initialized "${node}"; then
      log "Joining ${node} to Raft leader https://vault-1:8200..."
      if ! compose exec -T "${node}" vault operator raft join \
        -leader-ca-cert=/vault/certs/ca.crt \
        https://vault-1:8200 >/dev/null 2>&1; then
        sleep 2
        node_is_initialized "${node}" || die "Failed to join ${node} to Raft cluster."
      fi
    else
      log "${node} already joined Raft cluster via retry_join."
    fi
    unseal_node "${node}"
  done

  wait_for_lb_active

  local root_token
  root_token="$(json_field "data['root_token']")"

  log "Enabling file audit device at /vault/logs/audit.log..."
  if ! compose exec -T -e VAULT_TOKEN="${root_token}" vault-1 \
    vault audit list -format=json 2>/dev/null | grep -q '"file/"'; then
    compose exec -T -e VAULT_TOKEN="${root_token}" vault-1 \
      vault audit enable file file_path=/vault/logs/audit.log >/dev/null
  fi

  log "Bootstrapping KV v2, AppRole, Transit, and Dynamic Postgres via vault-bootstrap..."
  compose run --rm -e VAULT_TOKEN="${root_token}" vault-bootstrap

  log "Production Vault cluster initialized and bootstrapped!"
  cmd_status
}

cmd_unseal() {
  for node in vault-1 vault-2 vault-3; do
    unseal_node "${node}"
  done
  wait_for_lb_active
  cmd_status
}

cmd_status() {
  for node in vault-1 vault-2 vault-3; do
    printf '\n=== %s ===\n' "${node}"
    compose exec -T "${node}" vault status || true
  done

  if [[ -f "${INIT_FILE}" ]]; then
    local root_token
    root_token="$(json_field "data['root_token']")"
    printf '\n=== Raft Peers ===\n'
    compose exec -T -e VAULT_ADDR=https://vault-lb:8200 -e VAULT_TOKEN="${root_token}" \
      vault-1 vault operator raft list-peers || true
  fi
}

cmd_snapshot() {
  require_init_file
  local root_token ts out_file
  root_token="$(json_field "data['root_token']")"
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  out_file="${KEYS_DIR}/raft-${ts}.snap"
  compose exec -T -e VAULT_ADDR=https://vault-lb:8200 -e VAULT_TOKEN="${root_token}" \
    vault-1 vault operator raft snapshot save /tmp/raft.snap
  docker cp "vault-1:/tmp/raft.snap" "${out_file}"
  compose exec -T vault-1 rm -f /tmp/raft.snap
  chmod 0600 "${out_file}"
  log "Saved Raft snapshot to ${out_file}"
}

cmd_step_down() {
  require_init_file
  local root_token
  root_token="$(json_field "data['root_token']")"
  log "Stepping down active Raft leader..."
  compose exec -T -e VAULT_ADDR=https://vault-lb:8200 -e VAULT_TOKEN="${root_token}" \
    vault-1 vault operator step-down
  sleep 4
  cmd_status
}

cmd_down() {
  if [[ "${1:-}" == "--purge" ]]; then
    log "Stopping stack and removing volumes + local prod keys..."
    compose down -v
    rm -rf "${KEYS_DIR}"
  else
    log "Stopping stack (preserving Raft data volumes)..."
    compose down
  fi
}

usage() {
  cat <<EOF
Usage: $(basename "$0") <command>

Commands:
  up         Generate TLS certs (if missing) and start the 3-node prod Vault stack
  init       Initialize Raft cluster (5 shares / threshold 3), unseal all nodes,
             enable file audit logging, and bootstrap Vault engines/AppRole
  unseal     Unseal all sealed nodes (after container restart)
  status     Show vault status on all 3 nodes + Raft peer list
  snapshot   Save an encrypted Raft snapshot to .vault-prod-keys/
  step-down  Force active leader step-down to practice HA failover
  down       Stop containers (pass --purge to wipe volumes and .vault-prod-keys/)
EOF
}

case "${1:-}" in
  up) cmd_up ;;
  init) cmd_init ;;
  unseal) cmd_unseal ;;
  status) cmd_status ;;
  snapshot) cmd_snapshot ;;
  step-down) cmd_step_down ;;
  down) cmd_down "${2:-}" ;;
  *) usage; exit 1 ;;
esac
