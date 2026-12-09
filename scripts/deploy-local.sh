#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT INT TERM

log() {
  printf '[INFO] %s\n' "$*"
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "Required command not found: $1"
}

for cmd in docker kubectl; do
  require_cmd "$cmd"
done

NAMESPACE="${NAMESPACE:-vault-app}"
IMAGE_NAME="${IMAGE_NAME:-vault-practice-app}"
IMAGE_TAG="${IMAGE_TAG:-1.0.0}"
IMAGE_URI="${IMAGE_NAME}:${IMAGE_TAG}"

log "[1/5] Verifying Kubernetes cluster connectivity..."
kubectl cluster-info >/dev/null || die "Unable to reach Kubernetes cluster"
CONTEXT="$(kubectl config current-context 2>/dev/null || true)"
log "Using context: ${CONTEXT:-unknown}"

log "[2/5] Building container image '${IMAGE_URI}'..."
docker build -t "${IMAGE_URI}" "${ROOT_DIR}"

if [[ "${CONTEXT}" == kind-* ]] && command -v kind >/dev/null 2>&1; then
  KIND_CLUSTER="${CONTEXT#kind-}"
  log "Loading image into Kind cluster '${KIND_CLUSTER}'..."
  kind load docker-image "${IMAGE_URI}" --name "${KIND_CLUSTER}"
elif [[ "${CONTEXT}" == "minikube" ]] && command -v minikube >/dev/null 2>&1; then
  log "Loading image into Minikube..."
  minikube image load "${IMAGE_URI}"
fi

log "[3/5] Deploying lab Vault & namespace resources..."
kubectl apply -f "${ROOT_DIR}/k8s/namespace.yaml"
kubectl apply -f "${ROOT_DIR}/k8s/serviceaccount.yaml"
kubectl apply -f "${ROOT_DIR}/k8s/vault-dev.yaml"
kubectl -n "${NAMESPACE}" rollout status deployment/vault --timeout=120s

log "[4/5] Seeding secret/myapp & transit engine inside cluster Vault..."
VAULT_POD="$(kubectl -n "${NAMESPACE}" get pod -l app=vault -o jsonpath='{.items[0].metadata.name}')"
kubectl -n "${NAMESPACE}" exec "${VAULT_POD}" -- sh -eu -c '
  export VAULT_ADDR="http://127.0.0.1:8200"
  export VAULT_TOKEN="root"
  vault secrets list -format=json | grep -q "\"secret/\"" || vault secrets enable -path=secret kv-v2
  vault secrets list -format=json | grep -q "\"transit/\"" || vault secrets enable transit
  vault kv get secret/myapp >/dev/null 2>&1 || vault kv put secret/myapp username="admin" password="lab-secret-change-me" environment="kubernetes"
  vault read transit/keys/app-data-key >/dev/null 2>&1 || vault write -f transit/keys/app-data-key
'

log "[5/5] Deploying Vault-app..."
kubectl apply -f "${ROOT_DIR}/k8s/configmap.yaml"
sed "s|image: vault-practice-app:1.0.0|image: ${IMAGE_URI}|" \
  "${ROOT_DIR}/k8s/deployment.yaml" > "${TMP_DIR}/deployment.yaml"
kubectl apply -f "${TMP_DIR}/deployment.yaml"
kubectl apply -f "${ROOT_DIR}/k8s/service.yaml"
kubectl -n "${NAMESPACE}" rollout status deployment/vault-app --timeout=180s

log "Deployment complete! Access via:"
echo "  kubectl -n ${NAMESPACE} port-forward svc/vault-app 8080:80"
echo "  Open UI: http://localhost:8080"
