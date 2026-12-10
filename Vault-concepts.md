Vault setup

1. Local cluster
2. Dev vault
3. Prod/HA

- To make vault highly available we need to use statefulset
- Every pod will have stable identity, if you take mysql-0,1,2. Then mysql-0 will act as primary, remaining as secondary.
- mysql-0 --> application will write the data. Now datas will get replicated to mysql-1, mysql-2. If incase mysql-0 went down and not coming up then msql-1 act as primary and mysql-2 as secondary.
- why odd number we are choosing, its because of Quorum
