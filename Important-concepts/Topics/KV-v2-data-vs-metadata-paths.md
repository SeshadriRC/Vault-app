# KV v2 Configuration Path (`secret/data/jenkins/dev/app`) vs Configuration Metadata Path (`secret/metadata/jenkins/dev/app`)

In **HashiCorp Vault KV Secrets Engine v2** (the default `secret/` mount in modern Vault), every logical secret such as `secret/jenkins/dev/app` is split into separate sub-paths under the mount:

- **Configuration / Data path:** `secret/data/jenkins/dev/app`
- **Configuration metadata path:** `secret/metadata/jenkins/dev/app`

Think of it like a **database record vs its audit/catalog card**:

- **`secret/data/jenkins/dev/app`** holds the **actual secret payload** (the key-value configuration such as `DB_USER`, `DB_PASS`, `API_KEY`).
- **`secret/metadata/jenkins/dev/app`** holds **information *about* that secret** (version history, timestamps, retention rules, custom tags, and path listing) **without exposing any secret values**.

> **Note:** This split only exists in **KV v2**. In **KV v1**, there is no versioning and no `/data/` or `/metadata/` prefix—the path is simply `secret/jenkins/dev/app`.

---

## 1. Configuration Path (`secret/data/jenkins/dev/app`)

This is the **data endpoint** where Vault stores and serves the encrypted key-value pairs for each version of the secret.

### What it contains
- The actual secret keys and values (for example, `DB_USER`, `DB_PASS`).
- Per-version details for the requested version (`version`, `created_time`, `deletion_time`, `destroyed`, `custom_metadata`).

### What you can do on this path
| Capability / HTTP Method | Purpose |
| --- | --- |
| `read` (`GET`) | Fetch the plaintext secret key-value pairs (latest version, or `?version=N`). |
| `create` / `update` (`POST` / `PUT`) | Write a new version of the secret data. |
| `delete` (`DELETE`) | **Soft-delete** the latest version of the secret (can still be restored via `secret/undelete/...`). |

> **Important:** You **cannot** use `list` on `secret/data/...`. Listing secret names/folders in KV v2 always happens under `secret/metadata/...`.

### Example API response (`GET /v1/secret/data/jenkins/dev/app`)
```json
{
  "data": {
    "data": {
      "DB_USER": "app_user",
      "DB_PASS": "s3cr3t-password"
    },
    "metadata": {
      "created_time": "2026-12-16T06:30:00Z",
      "custom_metadata": null,
      "deletion_time": "",
      "destroyed": false,
      "version": 2
    }
  }
}
```
Notice that the response includes the **actual sensitive values** inside `data.data`, along with metadata for that single version (`version: 2`).

---

## 2. Configuration Metadata Path (`secret/metadata/jenkins/dev/app`)

This is the **metadata & directory endpoint** where Vault tracks the secret's lifecycle, version history, and folder structure—without ever returning the secret values themselves.

### What it contains
- Version tracking across **all** versions (`current_version`, `oldest_version`, and a `versions` map showing `created_time`, `deletion_time`, and `destroyed` for every version `1`, `2`, `3`, ...).
- Secret-level configuration settings:
  - `max_versions`: Maximum number of versions to retain before older ones are automatically purged.
  - `cas_required`: Whether Check-And-Set (`cas`) is required on writes to prevent accidental overwrites.
  - `delete_version_after`: Automatic TTL after which a version is deleted.
  - `custom_metadata`: Non-sensitive key-value tags attached to the secret (owner, team, app, etc.).

### What you can do on this path
| Capability / HTTP Method | Purpose |
| --- | --- |
| `read` (`GET`) | Inspect version history and secret-level settings (no secret values returned). |
| `list` (`LIST`) | Browse/list child keys and sub-paths (used by `vault kv list` and the Vault UI). |
| `create` / `update` (`POST` / `PUT`) | Update metadata settings (`max_versions`, `cas_required`, `delete_version_after`, `custom_metadata`) without creating a new secret version. |
| `delete` (`DELETE`) | **Permanently deletes ALL versions and ALL metadata** for `jenkins/dev/app`! |

> **Critical Warning:** `DELETE` on `secret/data/jenkins/dev/app` only soft-deletes the latest version. `DELETE` on `secret/metadata/jenkins/dev/app` **irreversibly destroys every version and all metadata** of the secret.

### Example API response (`GET /v1/secret/metadata/jenkins/dev/app`)
```json
{
  "data": {
    "cas_required": false,
    "created_time": "2026-12-15T10:00:00Z",
    "current_version": 2,
    "custom_metadata": {
      "env": "dev",
      "owner": "platform-team"
    },
    "delete_version_after": "0s",
    "max_versions": 10,
    "oldest_version": 1,
    "updated_time": "2026-12-16T06:30:00Z",
    "versions": {
      "1": {
        "created_time": "2026-12-15T10:00:00Z",
        "deletion_time": "",
        "destroyed": false
      },
      "2": {
        "created_time": "2026-12-16T06:30:00Z",
        "deletion_time": "",
        "destroyed": false
      }
    }
  }
}
```
Notice that **no secret values (`DB_USER`, `DB_PASS`) appear anywhere** in the metadata response.

---

## 3. Side-by-Side Comparison

| Aspect | Configuration Path (`secret/data/jenkins/dev/app`) | Configuration Metadata Path (`secret/metadata/jenkins/dev/app`) |
| --- | --- | --- |
| **Primary purpose** | Read, write, and soft-delete actual secret values | View version history, configure retention/CAS, list paths, or permanently delete all versions |
| **Exposes secret values?** | **Yes** (sensitive plaintext values on `read`) | **No** (never returns secret key-value pairs) |
| **Scope of version info** | Single version (latest or `?version=N`) | All versions (`versions` map, `oldest_version`, `current_version`) |
| **Supports `list`?** | **No** | **Yes** (`list` on `secret/metadata/...` powers `vault kv list` and UI browsing) |
| **Effect of `delete`** | Soft-deletes the latest version (recoverable with `undelete`) | **Permanently destroys ALL versions and metadata** (irreversible) |
| **Typical least-privilege access for CI/CD (Jenkins)** | `capabilities = ["read"]` | `capabilities = ["read", "list"]` (or omitted if Jenkins only fetches exact known paths) |

---

## 4. How Vault CLI, HTTP API, Policies, and Jenkins Map These Paths

A common source of confusion is that **high-level tools hide `/data/` and `/metadata/`**, while **Vault policies and raw HTTP APIs require them**.

| Action | Logical Path (`vault kv` CLI / Jenkins) | Underlying Vault API & Policy Path |
| --- | --- | --- |
| Read secret values | `vault kv get secret/jenkins/dev/app` | `GET /v1/secret/data/jenkins/dev/app` |
| Write new secret version | `vault kv put secret/jenkins/dev/app DB_USER=app_user` | `POST /v1/secret/data/jenkins/dev/app` |
| Soft-delete latest version | `vault kv delete secret/jenkins/dev/app` | `DELETE /v1/secret/data/jenkins/dev/app` |
| Read version history & settings | `vault kv metadata get secret/jenkins/dev/app` | `GET /v1/secret/metadata/jenkins/dev/app` |
| Update `max_versions` / tags | `vault kv metadata put -max-versions=5 secret/jenkins/dev/app` | `POST /v1/secret/metadata/jenkins/dev/app` |
| List secrets in folder | `vault kv list secret/jenkins/dev/` | `LIST /v1/secret/metadata/jenkins/dev/` |
| Permanently delete all versions | `vault kv metadata delete secret/jenkins/dev/app` | `DELETE /v1/secret/metadata/jenkins/dev/app` |

### Example Least-Privilege Vault Policy (`jenkins-policy.hcl`)

```hcl
# Allows Jenkins to read the actual secret values at secret/jenkins/dev/app
path "secret/data/jenkins/dev/app" {
  capabilities = ["read"]
}

# Allows Jenkins / operators to list paths and view version metadata (optional if only exact reads are needed)
path "secret/metadata/jenkins/dev/app" {
  capabilities = ["read", "list"]
}
```

### Example in a `Jenkinsfile` (`hashicorp-vault-plugin` with KV v2)

```groovy
def secrets = [
    [
        // Omit '/data/' in Jenkinsfile when engineVersion is 2;
        // the plugin translates this to secret/data/jenkins/dev/app automatically.
        path: 'secret/jenkins/dev/app',
        engineVersion: 2,
        secretValues: [
            [envVar: 'DB_USER', vaultKey: 'DB_USER'],
            [envVar: 'DB_PASS', vaultKey: 'DB_PASS']
        ]
    ]
]
```

---

## 5. Common Gotchas

1. **Granting `secret/jenkins/dev/app` in an HCL policy (forgetting `/data/`):**
   - Results in `403 permission denied` when reading or writing secrets on a KV v2 mount, because KV v2 routes secret reads/writes through `secret/data/...`.
2. **Including `/data/` in `Jenkinsfile` (`withVault`):**
   - With `engineVersion: 2`, the Jenkins Vault plugin prepends `/data/` for you. Passing `secret/data/jenkins/dev/app` in the `Jenkinsfile` causes it to request `secret/data/data/jenkins/dev/app`, returning `404` / empty secrets.
3. **Granting `secret/metadata/...` without `secret/data/...`:**
   - The user/UI can browse folders (`list`) and see that `jenkins/dev/app` exists with version history, but gets `403 permission denied` when trying to view or fetch the actual secret values.
4. **Granting `secret/data/...` without `secret/metadata/...`:**
   - An application or pipeline can fetch the secret directly by exact path (`vault kv get secret/jenkins/dev/app`), **but** cannot browse folders in the Vault UI or run `vault kv list`.
5. **Accidental permanent deletion:**
   - Never grant `delete` on `secret/metadata/...` to CI/CD pipelines unless intentionally allowed—deleting the metadata path wipes all versions permanently.

---

## 6. Other KV v2 Sub-Paths (Quick Reference)

Besides `data` and `metadata`, KV v2 uses a few specialized sub-paths under `secret/`:

| Path | Purpose |
| --- | --- |
| `secret/data/<path>` | Read, create/update, and soft-delete latest secret values |
| `secret/metadata/<path>` | Read/list/update metadata and permanently delete all versions |
| `secret/delete/<path>` | Soft-delete specific versions (e.g., `versions: [1, 2]`) |
| `secret/undelete/<path>` | Restore soft-deleted versions |
| `secret/destroy/<path>` | Permanently destroy specific versions while keeping metadata |
| `secret/config` | Mount-wide defaults (`max_versions`, `cas_required`, `delete_version_after`) |

---

## 7. DevOps Interview Perspective

**Interviewer: Why does a KV v2 policy need both `secret/data/...` and `secret/metadata/...`, and what is the difference between them?**

**Interview-ready answer:**
> "In Vault KV v2, secret storage is separated from secret versioning and directory metadata. The `secret/data/<path>` endpoint holds the actual encrypted key-value pairs for a secret version, so granting `read` on `secret/data/jenkins/dev/app` allows an application like Jenkins to fetch the secret values. The `secret/metadata/<path>` endpoint stores version history, timestamps, retention settings (`max_versions`, `cas_required`), and powers `list` operations in the CLI and UI—without exposing any secret values. Separating them enables least-privilege policies: for example, an auditor or operator can inspect versions and list paths via `secret/metadata/...` without being able to read sensitive secret values from `secret/data/...`, and we can prevent pipelines from permanently wiping all secret versions by withholding `delete` on `secret/metadata/...`."
