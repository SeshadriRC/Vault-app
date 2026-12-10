ui            = true
disable_mlock = false
cluster_name  = "vault-prod-practice"

api_addr     = "https://vault-2:8200"
cluster_addr = "https://vault-2:8201"

default_lease_ttl = "15m"
max_lease_ttl     = "24h"

listener "tcp" {
  address         = "0.0.0.0:8200"
  cluster_address = "0.0.0.0:8201"
  tls_cert_file   = "/vault/certs/vault-2.crt"
  tls_key_file    = "/vault/certs/vault-2.key"
  tls_min_version = "tls12"

  telemetry {
    unauthenticated_metrics_access = true
  }
}

storage "raft" {
  path    = "/vault/file"
  node_id = "vault-2"

  retry_join {
    leader_api_addr     = "https://vault-1:8200"
    leader_ca_cert_file = "/vault/certs/ca.crt"
  }

  retry_join {
    leader_api_addr     = "https://vault-3:8200"
    leader_ca_cert_file = "/vault/certs/ca.crt"
  }
}

telemetry {
  prometheus_retention_time = "30s"
  disable_hostname          = true
}
