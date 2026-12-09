# Least-privilege policy for vault-practice-app
# Grants access only to the app's KV v2 path, dynamic DB role, Transit key, and lease lifecycle.

path "secret/data/myapp" {
  capabilities = ["create", "read", "update"]
}

path "secret/data/myapp/*" {
  capabilities = ["create", "read", "update"]
}

path "secret/metadata/myapp" {
  capabilities = ["read", "list"]
}

path "secret/metadata/myapp/*" {
  capabilities = ["read", "list"]
}

path "database/creds/readonly-app" {
  capabilities = ["read"]
}

path "transit/encrypt/app-data-key" {
  capabilities = ["update"]
}

path "transit/decrypt/app-data-key" {
  capabilities = ["update"]
}

path "transit/keys/app-data-key" {
  capabilities = ["read"]
}

path "transit/keys/app-data-key/rotate" {
  capabilities = ["update"]
}

path "sys/leases/renew" {
  capabilities = ["update"]
}

path "sys/leases/revoke" {
  capabilities = ["update"]
}
