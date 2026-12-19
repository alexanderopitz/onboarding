# Security: identity lifecycle

The identity lifecycle is a security topic. Most identity problems do not come from creating accounts, but from what does **not** happen afterwards:

| Risk | Example | Control in the lab |
|---|---|---|
| **Orphaned accounts** | A former employee can still sign in via VPN | The leaver locks automatically, immediately or on the cut-off date, and verifies the result |
| **Privilege creep** | After three department changes someone has access to Sales, HR and Finance | The mover revokes every managed group that does not belong to the new role |
| **Accounts too early** | An account is active and unused two weeks before the start date | The joiner creates the account disabled and enables it on the start date |
| **Duplicate identities** | A webhook retry creates `max.smith2` | Idempotency via `employeeID` (`409`) |
| **Manual mistakes** | Wrong group, checklist forgotten | RBAC from one source, ticket with checklist |
| **Missing evidence** | An auditor asks: "When was the account locked?" | Audit log (AD API) + n8n executions + ticket note, linked by correlation ID |
| **Half-finished changes** | Account created, groups missing | The error workflow creates a high-priority ticket |

## Controls

### Least privilege for the automation
- n8n knows **no** AD credentials. It only has an API token that is limited to a few operations.
- The AD API only changes accounts **below `OU=Lab`**. `Administrator`, `krbtgt` and service accounts return `403`.
- **Adding** a group is only allowed for groups on the allowlist (`role-mapping.json`). Trying to grant `Domain Admins` returns `403`. Removing is allowed, because less access is never a risk.
- Target OUs also come only from the allowlist.
- Zammad: the service agent `n8n-automation` only has the *Agent* role and only access to the group *IT-Onboarding*. Its token is limited to `ticket.agent`; it has no admin rights.

### Input
- Webhooks are protected by a header token. A wrong token returns `403` before the workflow starts.
- Validation in n8n (business rules) **and** in the AD API (technical, a regex per field, 64 KB body limit).
- `samba-tool` is called with an argv list and no shell, so command injection is not possible. LDIF values are base64-encoded, so LDIF injection via line breaks is not possible either.
- HTML in tickets is escaped, so no stored XSS ends up in Zammad.

### Secrets
- All secrets are generated randomly (`scripts/init-env.*`) and only live in `.env`, which is in `.gitignore`.
- n8n stores credentials encrypted (`N8N_ENCRYPTION_KEY`). The plain-text file for the import only exists in a temporary directory.
- Exported workflows only contain credential **references**, never values. `export-workflows.*` additionally strips owner and project data.
- The initial password **never** appears in a log or in the webhook response. It is only stored in an **internal** ticket note that only agents can see. This is a lab shortcut; in production use a password manager or a Temporary Access Pass instead (see below).

### Traceability
- Audit log `/var/log/jml/audit.log` (volume `jml-audit`) in JSON Lines: timestamp, action, target, actor (correlation ID), details. Passwords are never logged.
- Every execution is stored in n8n, plus one ticket per event with a closing note.

```json
{"ts":"2026-12-19T19:56:18+00:00","action":"user.groups","target":"zoe.weiss","actor":"n8n:JML - Leaver:exec-15","result":"ok","added":[],"removed":["GG_All_Employees","GG_CRM_Users","GG_Sales","GG_VPN_Users"]}
```

### Network
- The AD API is not published on the host, only on the Docker network `jml`.
- Databases live in separate networks. Published ports are bound to `127.0.0.1` only.

## Lessons learned

**`samba-tool user setpassword` re-enables disabled accounts.**
In the first test run a departed employee's account was **active** again after the leaver had run (`userAccountControl: 512`). The workflow had disabled the account first and reset the password afterwards. Fixed on three levels:

1. **AD API:** A password reset restores the previous (disabled) state.
2. **Workflow:** The password is reset before the account is disabled.
3. **Verification:** The leaver checks the actual end state and reports deviations as an error ticket.

The takeaway: for security processes, "the API returned 200" is not enough. Verify the end state.

## Known limitations (deliberate in the lab)

| Topic | In the lab | In production |
|---|---|---|
| Transport | HTTP between containers, n8n/Zammad via `http://localhost` | TLS everywhere, reverse proxy, HSTS |
| Initial password | internal Zammad note | No passwords in tickets. The automation writes the initial password straight into a **password manager** (e.g. Bitwarden/Vaultwarden, 1Password, Passbolt, Keeper) as a one-time share or a vault entry for the new employee, and the ticket only links to it. Even better: a Temporary Access Pass or self-service onboarding, so nobody ever sees the password |
| Password handling | `samba-tool` receives the password as argv (visible via `ps` inside the container) | LDAPS `unicodePwd` modify or Kerberos kpasswd |
| Secrets | `.env` | Vault, Docker secrets, Key Vault |
| HR source | webhook with a static token | HR system as the *source of truth*, mTLS or HMAC-signed requests, replay protection |
| Approvals | none | Four-eyes principle for privileged roles (n8n *wait for approval*) |
| Deletion | accounts stay in `OU=Disabled` | scheduled job: delete after the retention period (GDPR) |
| Recertification | – | regular access reviews per manager |
| Systems | AD only | Entra ID/M365, SaaS via SCIM, business applications |
| Availability | one DC, no backups | two or more DCs, backups, monitoring |
| Leaver cut-off | n8n *Wait* (execution in the DB) | idempotent scheduler plus reconciliation against HR data |

## From lab to production

1. **Reconciliation:** A daily workflow compares HR data with AD and reports accounts without an active contract. This is the most important safety net in case a webhook gets lost.
2. **Signed webhooks** (HMAC over the body plus a timestamp) instead of a static token.
3. **Approval workflow** for roles with elevated privileges.
4. **Password handover via a password manager:** replace the internal ticket note with an API call to the password manager (most offer one) that creates a one-time share for the new employee.
5. **Deletion policy:** disable, delete after X days, archive the mailbox.
6. **Monitoring:** alerts on failed executions and on leaver verification failures.
7. **Threat model** for the automation: whoever controls n8n controls identities. So: n8n admin access with MFA and SSO, roles in n8n, separate instances.
