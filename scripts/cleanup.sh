#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${NAMESPACE:-vault-app}"

if command -v kubectl >/dev/null 2>&1; then
  kubectl delete namespace "${NAMESPACE}" --ignore-not-found --wait=true
  printf '[INFO] Deleted namespace %s\n' "${NAMESPACE}"
else
  printf '[ERROR] kubectl not found\n' >&2
  exit 1
fi
