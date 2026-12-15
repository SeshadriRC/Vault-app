In **HashiCorp Vault**, Sealed and Unsealed describe whether Vault can access its encrypted data and perform operations such as reading and writing secrets.

Think of Vault as a **locked bank locker**.

- **Sealed:** The locker is locked. Vault cannot access its encrypted secrets.
- **Unsealed:** The locker is unlocked. Vault can access secrets and serve requests.

## **1. Sealed state**

[Allocated Gold Storage - Gold & Silver Bullion Storage | Gold Bullion Co](https://images.openai.com/static-rsc-4/OF-iwlT0wTArVXhci_BlHH_c8U0Fnm-cwf7nPNmxsUAoz07iFKK9lpjyYzjcGH7xwetfpT8oiQ3TR-zSETTY9WR344YHFBkBB6yM4wvGtbxy-3OLw9MCq4G1DGYYuJ-5L-z7MF7qUwgRD6JyiTDf9KjUPobWI71zeO_afBe-PhA?purpose=inline)

Sealed

Vault's encryption key is not available in memory, so it cannot decrypt its stored data.

When Vault starts or restarts, it generally starts in a sealed state.

In this state:

- Cannot read secrets.
- Cannot write secrets.
- Cannot decrypt its encrypted storage.
- Requires an unseal operation before normal operation.

## **2. Unsealed state**

[What you need to know when buying a vault door?](https://images.openai.com/static-rsc-4/JMteODdmvD0vPNrvpnNVHvRlZG9ggloSfDHvMnql_E7HAucibeerdx4TJ2X10oPnbW-KlXPcNoJOozm_pQX0Bd8xkFMIV0f-Q-wQ-Z3Je8_O7vD-LGN60p2ohIrTqSmNZABATLdAdCX9-ExKpPIx0MeG_8ctdjaCH56eZXPxXMw?purpose=inline)

Unsealed

Vault has reconstructed the required key material and can decrypt its stored data.

In this state:

- Can read secrets.
- Can write secrets.
- Can authenticate applications.
- Can issue dynamic secrets.
- Can perform normal Vault operations.

## **3. How does unsealing work?**

Vault uses a mechanism called **Shamir's Secret Sharing** by default.

For example, imagine you configure:

- Key shares: 5
- Unseal threshold: 3

Vault generates five unseal key shares.

You need any three of those five shares to unseal Vault.

**Example: 5 key shares, threshold 3**

<img width="986" height="357" alt="image" src="https://github.com/user-attachments/assets/68ffcd35-9f99-4c44-b402-553fa41cf837" />


**3 of 5 shares provided**

Unsealed

Illustrative example. Any combination of three valid shares works.

You can submit the shares using:

```
vault operator unseal
```

Vault prompts you to enter an unseal key.

Repeat with different shares until the threshold is reached.

## **4. What happens when Vault restarts?**

| Event                           | Vault state |
| ------------------------------- | ----------- |
| Initial startup                 | Sealed      |
| After successful unseal         | Unsealed    |
| Vault restart                   | Sealed      |
| After another successful unseal | Unsealed    |

Important: Unseal keys are not the same as the root token.

- **Unseal keys:** Used to unseal Vault.
- **Root token:** Provides highly privileged administrative access.

## **5. DevOps interview perspective**

**Interviewer: What happens if Vault becomes sealed?**

Interview-ready answer:

"When Vault restarts, it generally enters a sealed state. In this condition, it cannot decrypt its encrypted storage or serve normal secret requests. We need to perform the unseal operation using the configured unseal key shares until the required threshold is reached. Once unsealed, Vault can resume normal operations."

**Interviewer: Do we need to manually unseal Vault every time it restarts?**

"With Shamir's Secret Sharing, yes, manual unsealing is generally required after a restart. However, in production environments, we can configure Auto Unseal using a cloud KMS such as AWS KMS, Azure Key Vault or Google Cloud KMS."

## **6. Quick revision**

| Term        | Meaning                                           |
| ----------- | ------------------------------------------------- |
| Sealed      | Vault cannot decrypt its storage                  |
| Unsealed    | Vault can decrypt its storage                     |
| Unseal key  | Key share used to unseal Vault                    |
| Threshold   | Minimum number of key shares required             |
| Auto Unseal | Automatically unseals Vault using an external KMS |

**Relating this to your DevOps experience:** In your OpenShift banking project, you worked with Vault authentication through ServiceAccounts and AWS IAM role authentication. Remember that authentication and unsealing are two different things: even if an application has valid AWS IAM authentication, it cannot retrieve secrets from a sealed Vault.
