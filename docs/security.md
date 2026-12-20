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
| **Privileged access without control** | Someone becomes server admin through a job title change | Privileged groups need a four-eyes approval; the AD API refuses them without one ([approval.md](approval.md)) |
| **Changes past the process** | An admin adds someone to a group directly in AD | Samba audit log -> Loki -> Grafana alert -> security ticket ([detection.md](detection.md)) |
| **Leaked initial passwords** | Password in a ticket, chat or mail | One-time link from Password Pusher, the password never reaches n8n or Zammad ([password-handover.md](password-handover.md)) |
| **Forged or replayed HR events** | Someone replays a captured leaver/joiner request | HMAC signature with timestamp, replay cache, TLS, rate limit at the webhook gateway |

## Controls

### Least privilege for the automation
- n8n knows **no** AD credentials. It only has an API token that is limited to a few operations.
- The AD API only changes accounts **below `OU=Lab`**. `Administrator`, `krbtgt` and service accounts return `403`.
- **Adding** a group is only allowed for groups on the allowlist (`role-mapping.json`). Trying to grant `Domain Admins` returns `403`. Removing is allowed, because less access is never a risk.
- Target OUs also come only from the allowlist.
- **Privileged groups** (`privilegedGroups` in the role model) are never granted automatically. The AD API only accepts them with an approval reference (ticket, approver, requester) and refuses approver = requester. See [approval.md](approval.md).
- Zammad: the service agent `n8n-automation` only has the *Agent* role, full access to *IT-Onboarding* and *IT-Security*, and in *IT-Approvals* only `create` + `read`. So it can file approval requests but never decide them. Its token is limited to `ticket.agent`; it has no admin rights.
- Password Pusher: logins, sign-ups and anonymous pushes are disabled. Only the AD API can create links (API token; Password Pusher stores only its SHA-256 digest).

### Webhook gateway (HR system -> n8n)
The HR system never talks to n8n directly. It sends its events to a small nginx gateway (`proxy/`, njs) on `https://localhost:8443`:

| Check | Result if it fails |
|---|---|
| TLS 1.2/1.3 only (self-signed lab certificate, pinned by the test scripts) | handshake refused |
| `POST` on one of the three webhook paths; everything else (n8n UI, REST API, test webhooks) is not exposed | `405` / `404` |
| `Content-Type: application/json` | `415` |
| `X-JML-Signature: v1=HMAC-SHA256(secret, "<timestamp>.<path>.<raw body>")`, compared in **constant time** | `401` |
| `X-JML-Timestamp` within +/- 5 minutes | `401` (old captures are useless) |
| Signature not seen before (replay cache, 10 minutes) | `409` |
| Rate limit 60 requests/minute per client IP (burst 20) | `429` |

Only then the gateway forwards the request to n8n and adds the internal `X-JML-Token` header. The HR system only knows the HMAC secret; n8n only knows the internal token. The path is part of the signature, so a signed joiner request cannot be replayed against `/leaver`.

```bash
ts=$(date +%s); path=/webhook/jml/joiner
sig=$({ printf '%s.%s.' "$ts" "$path"; cat samples/joiner.json; } | openssl dgst -sha256 -hmac "$JML_HMAC_SECRET" | sed 's/^.*= //')
curl --cacert certs/webhook-gateway.crt -H "X-JML-Timestamp: $ts" -H "X-JML-Signature: v1=$sig" \
     -H 'Content-Type: application/json' --data-binary @samples/joiner.json https://localhost:8443$path
```

### Input
- Behind the gateway, the n8n webhooks additionally require the internal header token. A wrong token returns `403` before the workflow starts.
- Validation in n8n (business rules) **and** in the AD API (technical, a regex per field, 64 KB body limit).
- `samba-tool` is called with an argv list and no shell, so command injection is not possible. LDIF values are base64-encoded, so LDIF injection via line breaks is not possible either.
- HTML in tickets is escaped, so no stored XSS ends up in Zammad.

### Secrets
- All secrets are generated randomly (`scripts/init-env.*`) and only live in `.env`, which is in `.gitignore`.
- n8n stores credentials encrypted (`N8N_ENCRYPTION_KEY`). The plain-text file for the import only exists in a temporary directory.
- Exported workflows only contain credential **references**, never values. `export-workflows.*` additionally strips owner and project data.
- The initial password **never** leaves the AD API except towards Password Pusher. n8n, Zammad, the webhook response and all logs only see a **one-time link** (1 view, 3 days). See [password-handover.md](password-handover.md), which also covers the passwordless way with an Entra Temporary Access Pass.

### Traceability
- Audit log `/var/log/jml/audit.log` (volume `jml-audit`) in JSON Lines: timestamp, action, target, actor (correlation ID), details. Passwords are never logged.
- Every execution is stored in n8n, plus one ticket per event with a closing note.

```json
{"ts":"2026-12-19T19:56:18+00:00","action":"user.groups","target":"zoe.weiss","actor":"n8n:JML - Leaver:exec-15","result":"ok","added":[],"removed":["GG_All_Employees","GG_CRM_Users","GG_Sales","GG_VPN_Users"]}
```

### Detection
- The AD API audit log and Samba's JSON audit log go to Loki (profile `siem`). Two Grafana rules fire on group or account changes that did **not** come through the AD API and open a ticket in `IT-Security`. See [detection.md](detection.md).

### Supply chain and CI
- Every push runs ruff, hadolint, shellcheck, gitleaks (whole history), pytest, Trivy (images and configuration) and the end-to-end test of the full stack ([.github/workflows/ci.yml](../.github/workflows/ci.yml)).
- The scanner images in CI are pinned by **digest**, so a moved tag cannot swap the scanner.
- The own images install security updates on every build; Trivy findings led to removing pip/setuptools from the lite image.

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
| Transport | TLS only at the webhook gateway (self-signed); HTTP between containers, n8n/Zammad/Password Pusher via `http://localhost` | TLS everywhere with a real CA, HSTS |
| Initial password | one-time link (Password Pusher) | Temporary Access Pass and passwordless onboarding, so nobody ever sees a password ([password-handover.md](password-handover.md)) |
| Password handling | `samba-tool` receives the password as argv (visible via `ps` inside the container) | LDAPS `unicodePwd` modify or Kerberos kpasswd |
| Secrets | `.env` | Vault, Docker secrets, Key Vault |
| HR source | HMAC-signed webhooks with replay protection | additionally mTLS, secret rotation with two valid keys, replay cache shared across gateway instances (e.g. Redis) |
| Approvals | four-eyes in Zammad, the AD API checks that an approval reference exists | the AD API verifies the approval itself in the ticket system (it trusts n8n here), approvals expire, privileged access is time-limited (PAM/JIT) |
| Detection | two Loki rules, alerts as tickets | SIEM with correlation (e.g. Wazuh/Sentinel), alerts on the AD API audit log as well, protection of the log pipeline itself |
| Deletion | accounts stay in `OU=Disabled` | scheduled job: delete after the retention period (GDPR) |
| Recertification | – | regular access reviews per manager |
| Systems | AD only | Entra ID/M365, SaaS via SCIM, business applications |
| Availability | one DC, no backups | two or more DCs, backups, monitoring |
| Leaver cut-off | n8n *Wait* (execution in the DB) | idempotent scheduler plus reconciliation against HR data |

## From lab to production

1. **Reconciliation:** A daily workflow compares HR data with AD and reports accounts without an active contract. This is the most important safety net in case a webhook gets lost.
2. **Passwordless onboarding:** Temporary Access Pass instead of an initial password ([password-handover.md](password-handover.md)).
3. **Deletion policy:** disable, delete after X days, archive the mailbox.
4. **Monitoring:** alerts on failed executions and on leaver verification failures.
5. **Threat model** for the automation: whoever controls n8n controls identities. So: n8n admin access with MFA and SSO, roles in n8n, separate instances.
