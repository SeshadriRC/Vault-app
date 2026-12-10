#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CERT_DIR="${CERT_DIR:-${REPO_ROOT}/vault/prod/certs}"
DAYS_CA="${DAYS_CA:-1825}"
DAYS_LEAF="${DAYS_LEAF:-365}"
FORCE="${1:-}"

TMP_DIR=""
cleanup() {
  local exit_code=$?
  if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
    rm -rf "${TMP_DIR}"
  fi
  exit "${exit_code}"
}
trap cleanup EXIT INT TERM

log() {
  printf '[certs] %s\n' "$*"
}

if ! command -v openssl >/dev/null 2>&1; then
  printf '[certs] ERROR: openssl is required\n' >&2
  exit 1
fi

if [[ "${FORCE}" != "--force" && -f "${CERT_DIR}/ca.crt" && -f "${CERT_DIR}/vault-1.crt" && -f "${CERT_DIR}/vault-2.crt" && -f "${CERT_DIR}/vault-3.crt" ]]; then
  log "TLS certificates already exist in ${CERT_DIR} (pass --force to regenerate)."
  exit 0
fi

mkdir -p "${CERT_DIR}"
TMP_DIR="$(mktemp -d)"

log "Generating private Root CA in ${CERT_DIR}..."
openssl genrsa -out "${CERT_DIR}/ca.key" 4096 2>/dev/null
openssl req -x509 -new -nodes \
  -key "${CERT_DIR}/ca.key" \
  -sha256 \
  -days "${DAYS_CA}" \
  -subj "/C=US/O=Vault-Practice/CN=Vault-Practice-Root-CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,digitalSignature,cRLSign,keyCertSign" \
  -out "${CERT_DIR}/ca.crt"

cat > "${TMP_DIR}/leaf-ext.cnf" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth,clientAuth
subjectAltName=@alt_names

[alt_names]
DNS.1 = vault-1
DNS.2 = vault-2
DNS.3 = vault-3
DNS.4 = vault-lb
DNS.5 = vault
DNS.6 = localhost
IP.1 = 127.0.0.1
EOF

for node in vault-1 vault-2 vault-3; do
  log "Generating TLS certificate for ${node}..."
  openssl genrsa -out "${CERT_DIR}/${node}.key" 2048 2>/dev/null
  openssl req -new \
    -key "${CERT_DIR}/${node}.key" \
    -subj "/C=US/O=Vault-Practice/CN=${node}" \
    -out "${TMP_DIR}/${node}.csr"
  openssl x509 -req \
    -in "${TMP_DIR}/${node}.csr" \
    -CA "${CERT_DIR}/ca.crt" \
    -CAkey "${CERT_DIR}/ca.key" \
    -CAcreateserial \
    -out "${CERT_DIR}/${node}.crt" \
    -days "${DAYS_LEAF}" \
    -sha256 \
    -extfile "${TMP_DIR}/leaf-ext.cnf" 2>/dev/null
done

# Ensure non-root container users (vault UID 100, appuser UID 10001) can read mounted certs
chmod 0644 "${CERT_DIR}/ca.crt" "${CERT_DIR}"/vault-*.crt "${CERT_DIR}"/vault-*.key
chmod 0600 "${CERT_DIR}/ca.key"
rm -f "${CERT_DIR}/ca.srl"

log "TLS certificates generated successfully in ${CERT_DIR}."
