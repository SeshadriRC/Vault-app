# HashiCorp Vault Production Setup & Concepts

> **Source**: [HashiCorp Vault Production Setup | Vault | DevOps (DevOps Shack)](https://www.youtube.com/watch?v=rMG7XZqN0PM)

---

## 1. Why HashiCorp Vault? (Problem Statement)

When applications (e.g., a Java service) connect to databases (e.g., MySQL) or external APIs, they need sensitive credentials such as:
- Database URL / Host
- Username & Password
- API Keys / Tokens

Storing these directly in Git repositories or Kubernetes manifests violates security best practices.

### Limitations of Native Kubernetes `Secret`
Kubernetes `Secret` objects offer two input fields:
- `data`: Values must be **Base64-encoded** — this is *encoding*, not encryption, and anyone with access can trivially decode it.
- `stringData`: Values are written in **plaintext**, directly exposing sensitive credentials in manifests.

### How HashiCorp Vault Solves This
1. **Encryption at Rest**: Sensitive data (DB credentials, API keys, etc.) is stored fully encrypted.
2. **Fine-Grained RBAC & Policies**: Create dedicated roles/identities with **least-privilege permissions** (e.g., read-only access to specific secret paths) so each application only accesses the secrets it needs.
3. **Secret Versioning & Lifecycle**: Supports secret rotation/versioning (via KV v2) and centralized auditing/access control.

---

## 2. Vault Deployment Modes

| Setup Type | Description | Persistence / HA | Use Case |
| :--- | :--- | :--- | :--- |
| **1. Local / VM Cluster** | Installed directly on a VM (e.g., Ubuntu / AWS EC2). | Depends on VM & storage setup | Simple/VM-based setups or CI integrations (e.g., Jenkins + Vault) |
| **2. Dev Vault (`dev` mode)** | Runs Vault in-memory inside a container/pod. | **No persistence** — data is lost on pod restart | Local learning, quick testing, prototyping |
| **3. Prod / HA Setup** | Multi-replica `StatefulSet` on Kubernetes with Integrated Raft storage + PVs. | **Persistent & Highly Available** | Production workloads |

---

## 3. Production / HA Architecture Concepts

### 3.1 `Deployment` vs. `StatefulSet`
- **Deployment**: Creates a `ReplicaSet` -> Pods with random suffixes (e.g., `pod1-xyz`). If a pod is deleted or rolled out, the replacement gets a new random name (`pod1-abc`).
- **StatefulSet** (required for Vault & stateful databases in production):
  1. **Stable Network Identity** (paired with a Headless Service, `clusterIP: None`): Pods receive predictable ordinal names (`vault-0`, `vault-1`, `vault-2` or `mysql-0`, `mysql-1`, `mysql-2`). If `vault-0` is deleted, its replacement retains the exact same name (`vault-0`) and stable DNS (`vault-0.<headless-svc>.<namespace>.svc.cluster.local`).
  2. **Dedicated Persistent Storage**: Each pod gets its own `PersistentVolumeClaim` (PVC) / `PersistentVolume` (PV), ensuring independent persistent state per replica.
  3. **Primary / Secondary Replication & Failover**:
     - Example (`mysql-0`, `mysql-1`, `mysql-2`): Applications write to `mysql-0` (**primary**), and data replicates to `mysql-1` and `mysql-2` (**secondaries**) to stay in sync.
     - If `mysql-0` goes down and does not recover, `mysql-1` is promoted to **primary** and `mysql-2` remains **secondary**, preventing downtime.

### 3.2 Quorum (Why Odd Replica Counts Are Used)
- **Quorum** is the minimum number of healthy nodes/pods required to reach consensus, elect a leader, and process decisions/writes.
- **Quorum Formula**:
  $$\text{Quorum} = \left\lfloor \frac{N}{2} \right\rfloor + 1$$
- **Why odd numbers (3, 5, ...)**:
  - **3 pods**: Quorum = **2**. Can tolerate **1 pod failure** (2 remaining pods maintain quorum). If 2 pods fail, the single remaining pod cannot reach quorum.
  - **5 pods**: Quorum = **3**. Can tolerate **2 pod failures**.
  - *(Note: The same quorum rule applies to HA Kubernetes control-plane master nodes.)*

<img width="1271" height="655" alt="image" src="https://github.com/user-attachments/assets/9a74e42d-8205-43f3-a4fa-88b87372b5b6" />


### 3.3 Storage Backend: Integrated Raft vs. Consul
- **Integrated Raft Storage (Recommended)**:
  - Built directly into Vault (`storage "raft"`), persisting encrypted data and logs to `/vault/data`.
  - Automatically handles **leader election** (active primary vs. standby secondary pods) and **data replication** across `vault-0`, `vault-1`, and `vault-2`.
- **Consul**:
  - An external storage backend alternative, but requires significantly more configuration and operational overhead compared to Integrated Raft.

---

## 4. Kubernetes Authentication & Secret Injection Flow

```mermaid
sequenceDiagram
    participant Pod as App Pod (ServiceAccount)
    participant K8s as Kubernetes API
    participant Vault as Vault HA Cluster (Raft)
    participant Sidecar as Vault Agent Injector Sidecar

    Pod->>Sidecar: Pod starts with Vault annotations
    Sidecar->>Vault: Sends K8s ServiceAccount JWT token
    Vault->>K8s: Verifies JWT signature & SA/Namespace via K8s Auth Config
    K8s-->>Vault: Token valid
    Vault-->>Sidecar: Issues scoped Vault Token (bound to Role + Policy)
    Sidecar->>Vault: Fetches secret (e.g., secret/data/mysql)
    Sidecar->>Pod: Renders secret to /vault/secrets/<file>
```

### Core Components of Pod-to-Vault Integration
1. **Kubernetes Auth Method**: Enabled in Vault (`kubernetes`) and configured with the cluster's Kubernetes API host URL, CA certificate, and a token-reviewer JWT so Vault can validate incoming pod tokens.
2. **Kubernetes ServiceAccount**: Created in the application namespace (e.g., `webapps`). Kubernetes automatically issues a signed **JWT** for that ServiceAccount.
3. **Vault Policy (`.hcl`)**: Defines exact paths and capabilities (`read`, `list`, `create`, `update`, `delete`). In production, grant **least-privilege** (`read`, `list`).
4. **Vault Role**: Binds a Kubernetes `ServiceAccount` + `Namespace` to one or more **Vault Policies**.
5. **Vault Agent Injector (Sidecar Pattern)**:
   - Deployed via Helm (`injector.enabled: true`).
   - Intercepts pods carrying `vault.hashicorp.com/*` annotations and injects a `vault-agent` sidecar container.
   - The sidecar authenticates using the pod's ServiceAccount, fetches secrets, renders them via Go templates (e.g., `export KEY=VALUE`), and writes them into the shared in-memory volume (`/vault/secrets/...`) for the application container to source and consume as environment variables (`$VAR`).

---

## 5. Step-by-Step Production Setup on AWS EKS (Walkthrough)

### Step 1: Cluster & Prerequisites (EKS)
1. Provision the EKS cluster (e.g., via Terraform; cluster v1.32 in demo) and configure `kubeconfig` via AWS CLI.
2. Install CLI tools: `kubectl`, `eksctl`, `helm`.
3. Associate IAM OIDC Provider (IRSA) so Kubernetes ServiceAccounts can assume AWS IAM roles:
   ```bash
   eksctl utils associate-iam-oidc-provider --cluster <cluster-name> --approve
   ```
4. Create the `ebs-csi-controller-sa` ServiceAccount with the AWS EBS CSI Driver IAM policy via `eksctl` (provisions via CloudFormation) and install cluster add-ons:
   - **EBS CSI Driver** (for dynamic EBS persistent volumes)
   - **Ingress Controller** & **cert-manager** (for TLS/HTTPS ingress in full production)

### Step 2: Create StorageClass (`sc.yaml`)
Define an EBS StorageClass with `WaitForFirstConsumer` so EBS volumes are only provisioned in the Availability Zone where the pod is scheduled:
```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: ebs-sc
provisioner: ebs.csi.aws.com
volumeBindingMode: WaitForFirstConsumer
```
Apply and verify:
```bash
kubectl apply -f sc.yaml
kubectl get sc
```

### Step 3: Deploy Vault HA via Helm (`vault-values.yaml`)
Create a dedicated namespace and add the HashiCorp Helm repository:
```bash
kubectl create namespace vault
helm repo add hashicorp https://helm.releases.hashicorp.com
helm repo update
```

Key `vault-values.yaml` configuration blocks explained in the session:
- `server.ha.enabled: true` & `server.ha.replicas: 3` -> Deploys Vault as a 3-pod `StatefulSet`.
- `server.ha.raft.enabled: true` -> Enables Integrated Raft storage.
- `server.ha.raft.config`:
  - `ui = true` -> Enables the Vault Web UI.
  - `listener "tcp"`: `address = "0.0.0.0:8200"` (API/UI port), `cluster_address = "0.0.0.0:8201"` (internal Raft/cluster port), `tls_disable = 1` *(demo only — keep TLS enabled in real production)*.
  - `storage "raft"`: `path = "/vault/data"`, plus `retry_join` blocks pointing to `vault-0`, `vault-1`, `vault-2` so nodes automatically join the Raft cluster.
- `server.dataStorage.storageClass: ebs-sc` -> Uses the custom EBS StorageClass for each pod's PVC.
- `server.extraEnvironmentVars.VAULT_LOG_LEVEL: "debug"` -> Sets log verbosity (options include `debug`, `warn`, etc.).
- `injector.enabled: true` -> Enables the Vault Agent Injector mutating webhook/sidecar injector.
- `ui.enabled: true` -> Enables UI service/exposure.

Install (or update with `helm upgrade --install`):
```bash
helm install vault hashicorp/vault -n vault -f vault-values.yaml
kubectl get all -n vault
```
> **Note**: Pods `vault-0`, `vault-1`, and `vault-2` will be in `Running` state (`0/1 Ready`) because Vault starts **sealed**.

### Step 4: Expose Vault UI/API (`svc.yaml`)
- By default, Helm creates a headless service (`ClusterIP: None`) for stable StatefulSet pod identities and an internal `ClusterIP` service.
- Apply a `LoadBalancer` Service (`svc.yaml`) targeting port `8200` to access the Vault UI externally (in production, prefer Ingress + TLS).

### Step 5: Initialize & Unseal Vault (Shamir's Secret Sharing)
Initialize Vault on `vault-0`:
```bash
kubectl exec -n vault vault-0 -- vault operator init
```
- **Output**: **5 Unseal Keys** + **1 Initial Root Token** (store these securely).
- **Shamir's Secret Sharing**: Vault splits the master encryption key into **5 shares** and requires a threshold of **any 3 keys** to reconstruct the key and unseal a pod. Using split shares prevents a single keyholder from compromising the cluster.

Unseal **each** pod (`vault-0`, `vault-1`, `vault-2`) with at least 3 unseal keys until `Sealed: false`:
```bash
kubectl exec -n vault vault-0 -- vault operator unseal <unseal-key-1>
kubectl exec -n vault vault-0 -- vault operator unseal <unseal-key-2>
kubectl exec -n vault vault-0 -- vault operator unseal <unseal-key-3>

# Repeat for vault-1 and vault-2
kubectl get pods -n vault   # All 3 pods should now show 1/1 Ready
```

Log in using the Initial Root Token (CLI & Web UI at `http://<LB-URL>:8200`):
```bash
kubectl exec -n vault vault-0 -- vault login <initial-root-token>
```
> **Production Tip**: Use the root token only for initial bootstrapping; configure scoped tokens/auth methods and revoke or lock down the root token afterward.

### Step 6: Enable KV v2 Secrets Engine & Store Secrets
- **Why KV v2?** KV v2 supports **secret versioning** (`v1`, `v2`, ...). When credentials expire or must be rotated, updating them creates a new version while retaining version history.
- **Data vs. Metadata Paths in KV v2**:
  - Actual key-value secrets live under `<mount>/data/<path>` (e.g., `secret/data/mysql`).
  - Version history and metadata live under `<mount>/metadata/<path>` (e.g., `secret/metadata/mysql`).

Enable KV v2 and write secrets (via CLI or Vault UI -> *Secrets Engines*):
```bash
kubectl exec -n vault vault-0 -- vault secrets enable -path=secret kv-v2

kubectl exec -n vault vault-0 -- vault kv put secret/mysql username=root password=<secret>
kubectl exec -n vault vault-0 -- vault kv put secret/frontend api_key=<secret>
```

### Step 7: Configure Kubernetes Auth, Policy, Role & ServiceAccount

1. **Create application namespace and ServiceAccount**:
   ```bash
   kubectl create namespace webapps
   kubectl create serviceaccount <app-sa> -n webapps
   ```

2. **Enable and configure Kubernetes Auth in Vault**:
   ```bash
   kubectl exec -n vault vault-0 -- vault auth enable kubernetes

   # Configure with token_reviewer_jwt, kubernetes_host, and kubernetes_ca_cert
   kubectl exec -n vault vault-0 -- vault write auth/kubernetes/config \
     token_reviewer_jwt="<sa-jwt>" \
     kubernetes_host="https://<k8s-api-host>" \
     kubernetes_ca_cert=@/var/run/secrets/kubernetes.io/serviceaccount/ca.crt
   ```

3. **Create a Vault Policy (`myapp-policy.hcl`)**:
   > Notice that policies for KV v2 **must** include `/data/` and `/metadata/` in the path.
   ```hcl
   path "secret/data/mysql" {
     capabilities = ["read", "list"] # Demo used create/update/read/delete; use read/list in prod
   }

   path "secret/data/frontend" {
     capabilities = ["read", "list"]
   }

   path "secret/metadata/*" {
     capabilities = ["read", "list"]
   }
   ```
   Copy into `vault-0` and apply:
   ```bash
   kubectl cp myapp-policy.hcl vault/vault-0:/tmp/myapp-policy.hcl
   kubectl exec -n vault vault-0 -- vault policy write myapp-policy /tmp/myapp-policy.hcl
   ```

4. **Create a Vault Role binding the ServiceAccount to the Policy**:
   ```bash
   kubectl exec -n vault vault-0 -- vault write auth/kubernetes/role/<app-role> \
     bound_service_account_names=<app-sa> \
     bound_service_account_namespaces=webapps \
     policies=myapp-policy \
     ttl=24h
   ```

### Step 8: Inject Secrets into Application Pods via Annotations
In the application's Kubernetes `Deployment` manifest (under `spec.template.metadata.annotations` and `spec.template.spec.serviceAccountName`):
```yaml
spec:
  template:
    metadata:
      annotations:
        vault.hashicorp.com/agent-inject: "true"
        vault.hashicorp.com/role: "<app-role>"
        vault.hashicorp.com/agent-inject-secret-config: "secret/data/mysql"
        vault.hashicorp.com/agent-inject-template-config: |
          {{- with secret "secret/data/mysql" -}}
          export DB_USER="{{ .Data.data.username }}"
          export DB_PASS="{{ .Data.data.password }}"
          {{- end -}}
    spec:
      serviceAccountName: <app-sa>
```
- The Go template formats secrets as shell `export` statements inside `/vault/secrets/config`.
- The container entrypoint sources `/vault/secrets/config` so the application consumes credentials as environment variables (`$DB_USER`, `$DB_PASS`).
- Verify deployment & logs:
  ```bash
  kubectl apply -f app-deployment.yaml -n webapps
  kubectl get all -n webapps
  kubectl logs <pod-name> -n webapps
  ```

---

## 6. Operational Q&A & Key Takeaways

- **What happens if a Vault pod goes down after applications are deployed?**
  - Because Vault runs as a 3-pod HA `StatefulSet` with Raft, losing 1 pod does **not** cause downtime — the remaining 2 pods maintain quorum and continue serving secrets.
  - If your environment requires surviving multiple simultaneous node/pod failures, scale to a higher odd replica count (e.g., **5 pods** -> tolerates 2 failures while preserving quorum of 3).
- **CLI Execution Note**:
  - If the `vault` CLI is not installed on your local/bastion machine, commands can be run directly inside the active pod via `kubectl exec -n vault vault-0 -- vault <command>`.
- **Production Hardening Reminders from the Session**:
  - Do **not** disable TLS (`tls_disable = 1` was used only for demo simplicity); enable TLS end-to-end and front with Ingress + `cert-manager` (HTTPS).
  - Restrict Vault policies to `read` / `list` for application roles rather than granting `create` / `update` / `delete`.
  - Never expose or commit unseal keys or the root token in Git.
