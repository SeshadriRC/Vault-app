# HashiCorp Vault Practice App (`Vault-app`)

A hands-on **FastAPI + HashiCorp Vault + PostgreSQL** practice application built for DevOps secrets-management labs, **GitLab CI/CD Day 22 integration**, **AppRole authentication**, **KV v2 versioning**, **Dynamic PostgreSQL credentials**, and **Transit Encryption-as-a-Service (EaaS)**.

---

## Repository Structure

- `app/main.py` — FastAPI REST API + Web UI (`/healthz`, `/readyz`, `/api/vault/status`, `/api/kv/*`, `/api/db/*`, `/api/transit/*`, `/api/env-compare`)
- `app/vault_client.py` — Thread-safe `hvac` wrapper supporting `approle`, `token`, `kubernetes`, and `jwt` authentication
- `app/config.py` — Environment/file credential loader and secret masking helpers
- `app/static/index.html` — Dark-mode Web UI for testing KV v2, dynamic Postgres leases, and Transit encrypt/decrypt/rotate
- `app/test_main.py` — Offline `pytest` unit tests using `FastAPI TestClient`
- `Dockerfile` — Non-root (`10001:10001`) `python:3.12-slim` container listening on port `8000`
- `docker-compose.yml` — Local dev lab stack: `vault` (`hashicorp/vault:1.17` in `-dev` mode) + `postgres:16-alpine` + `vault-init` + `vault-app`
- `docker-compose.prod.yml` — **Production-mode 3-node Raft HA cluster** with TLS, `mlock`, Shamir init/unseal, file audit logging, and HAProxy leader routing (see [vault/prod/README.md](vault/prod/README.md))
- `vault/policies/vault-app-policy.hcl` — Least-privilege Vault HCL policy
- `vault/init-vault.sh` — Idempotent bootstrap configuring KV v2 (`secret/myapp`), AppRole (`vault-app`), Postgres dynamic role (`readonly-app`), and Transit key (`app-data-key`)
- `.gitlab-ci.yml` — Day 22 GitLab CI/CD pipeline (`unit_tests`, `fetch_secrets` via Token or AppRole + masked `dotenv` artifact, `build_app`, `deploy_preview`)
- `k8s/` — Kubernetes manifests (`Namespace`, `ServiceAccount`, `ConfigMap`, lab `Vault`, hardened `Deployment`, `Service`)
- `scripts/` — `deploy-local.sh`, `cleanup.sh`, and `bootstrap-vault-ec2.sh`
- `docs/ubuntu-native-vault.md` — Native Ubuntu Server (`systemd` + Raft + TLS) installation and external tool integration guide

---

## Quick Start 1: Local Full Stack (Docker Compose)

Start Vault, PostgreSQL, automatic Vault bootstrap (`vault-init`), and `vault-app` (authenticating via **AppRole**):

```bash
docker compose up -d --build
```

Open the UI & API docs:
- **Vault Practice Web Console:** `http://localhost:8000`
- **Swagger / OpenAPI Docs:** `http://localhost:8000/docs`
- **Vault Server UI:** `http://localhost:8200/ui` (dev token: `root`)

What to practice inside the UI:
1. **Vault Status & Auth**: Inspect active AppRole token policies (`vault-app-policy`) and remaining TTL.
2. **KV v2 Secrets (`secret/myapp`)**: Read masked values, toggle reveal, write a new version, and inspect version history.
3. **Dynamic PostgreSQL Credentials**: Generate short-lived database credentials (`v-approle-readonly-app-...`), run a live SQL identity query (`SELECT current_user, current_database(), now()`), renew the lease `+300s`, and revoke it immediately.
4. **Transit EaaS**: Encrypt plaintext into `vault:v1:...` ciphertext, rotate the encryption key to `v2`, and verify decryption still works across key versions.

Tear down when finished:

```bash
docker compose down -v
```

---

## Quick Start 2: Run Unit Tests Offline

No running Vault or Postgres instance is required:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r app/requirements.txt
cd app && pytest -v
```

---

## Quick Start 3: GitLab CI/CD Integration (Day 22 Lab)

1. Run Vault on a reachable host (e.g., EC2 with port `8200` allowed in its Security Group) using `./scripts/bootstrap-vault-ec2.sh`, or expose your local Vault via a self-hosted GitLab Runner.
2. In your GitLab project, go to **Settings → CI/CD → Variables** and add:
   - `VAULT_ADDR` = `http://<VAULT-PUBLIC-IP>:8200`
   - Either `VAULT_ROLE_ID` + `VAULT_SECRET_ID` *(recommended, Masked)* **or** `VAULT_TOKEN` *(lab only, Masked)*
3. Push this repo to GitLab; `.gitlab-ci.yml` runs `unit_tests`, fetches `secret/data/myapp` in `fetch_secrets`, passes `DB_USER` and `DB_PASS` downstream using `artifacts:reports:dotenv`, and keeps secret values out of logs.

---

## Quick Start 4: Local Kubernetes (Kind / Minikube)

```bash
./scripts/deploy-local.sh
kubectl -n vault-app port-forward svc/vault-app 8080:80
```

Clean up:

```bash
./scripts/cleanup.sh
```
