# Production Vault Practice Cluster (Docker Compose)

This setup runs a **production-mode 3-node HashiCorp Vault Raft cluster** with **end-to-end TLS**, **mlock**, **Shamir init/unseal (5 shares / threshold 3)**, **file audit logging**, **HAProxy active-leader routing**, **PostgreSQL dynamic credentials**, and **`vault-app`**.

## Architecture

| Service | Host Port | Purpose |
| --- | --- | --- |
| `vault-lb` | `https://localhost:8200` | HAProxy TCP/TLS passthrough routing strictly to the active unsealed Raft leader (`GET /v1/sys/health == 200`) |
| `vault-lb` (stats) | `http://localhost:8404/stats` | HAProxy health & failover dashboard |
| `vault-1`, `vault-2`, `vault-3` | `https://localhost:8201..8203` | 3-node Raft Integrated Storage cluster (`vault-prod-practice`) with persistent Docker volumes |
| `postgres` | `localhost:5432` | Target PostgreSQL database for dynamic credentials |
| `vault-app` | `http://localhost:8000` | FastAPI practice app authenticating via **AppRole** over TLS (`VAULT_CACERT=/vault/certs/ca.crt`) |

---

## Quick Start

```bash
# 1. Generate private CA + node TLS certs and start the cluster
./scripts/vault-prod.sh up

# 2. Initialize Raft (5 key shares / threshold 3), unseal all 3 nodes,
#    enable audit logging, and bootstrap KV v2 / AppRole / Transit / Postgres
./scripts/vault-prod.sh init
```

Open:
- **Vault Practice App**: `http://localhost:8000`
- **Vault Active Leader UI**: `https://localhost:8200/ui` (root token is in `.vault-prod-keys/init.json`)
- **HAProxy Stats**: `http://localhost:8404/stats`

---

## Production Operations Labs to Practice

### 1. CLI Access with TLS Verification
```bash
export VAULT_ADDR="https://127.0.0.1:8200"
export VAULT_CACERT="$PWD/vault/prod/certs/ca.crt"
export VAULT_TOKEN="$(python3 -c "import json; print(json.load(open('.vault-prod-keys/init.json'))['root_token'])")"

vault status
vault operator raft list-peers
```

### 2. Leader Failover (`step-down` & node outage)
```bash
# Trigger graceful leader election
./scripts/vault-prod.sh step-down

# Or simulate sudden leader crash
docker stop vault-1
./scripts/vault-prod.sh status
# Note: https://localhost:8200 and http://localhost:8000 keep working with quorum (2/3)!
docker start vault-1
./scripts/vault-prod.sh unseal
```

### 3. Seal / Unseal Behavior Across Restarts
```bash
docker compose -f docker-compose.prod.yml restart vault-2
./scripts/vault-prod.sh status     # vault-2 starts SEALED (unlike dev mode!)
./scripts/vault-prod.sh unseal     # unseals using 3 of 5 Shamir key shares
```

### 4. Raft Snapshots & Disaster Recovery
```bash
./scripts/vault-prod.sh snapshot
ls -lh .vault-prod-keys/raft-*.snap
```

### 5. Inspect Audit Logs & Prometheus Metrics
```bash
# Audit log (on the active leader)
docker exec vault-1 tail -n 5 /vault/logs/audit.log

# Prometheus metrics endpoint
curl --cacert vault/prod/certs/ca.crt "https://127.0.0.1:8200/v1/sys/metrics?format=prometheus" | head -n 20
```

### 6. Clean Teardown
```bash
# Keep data volumes (nodes stay initialized, restart sealed):
./scripts/vault-prod.sh down

# Wipe everything (volumes, certs keys, snapshots):
./scripts/vault-prod.sh down --purge
```
