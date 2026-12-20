# Workflows

All workflows are stored as exported n8n JSON in [`workflows/`](../workflows) and are imported automatically on the first start.

| File | Workflow | ID | Trigger |
|---|---|---|---|
| `00-jml-error-handler.json` | JML - Error Handler | `jmlErrorHandler1` | Error Trigger |
| `01-jml-joiner.json` | JML - Joiner | `jmlJoinerFlow001` | `POST /webhook/jml/joiner` |
| `02-jml-mover.json` | JML - Mover | `jmlMoverFlow0001` | `POST /webhook/jml/mover` |
| `03-jml-leaver.json` | JML - Leaver | `jmlLeaverFlow001` | `POST /webhook/jml/leaver` |
| `04-jml-access-approval.json` | JML - Access Approval | `jmlApprovalFlow01` | `POST /webhook/jml/approval` (Zammad trigger) |
| `05-jml-security-alert.json` | JML - Security Alert | `jmlSecAlertFlow1` | `POST /webhook/jml/security-alert` (Grafana) |

**Common principles**

- **Authentication:** The HR system signs its requests (HMAC with timestamp) and sends them to the **webhook gateway** on `https://localhost:8443`, which checks signature, age, replays and rate limit ([security.md](security.md#webhook-gateway-hr-system---n8n)). Only then the gateway calls n8n with the internal header `X-JML-Token` (credential *JML Webhook (gateway)*). Without it n8n answers `403`. Zammad and Grafana call their webhooks on the internal network with their own bearer tokens.
- **Validate first:** Invalid input is rejected with `400` and a list of errors before anything changes in AD.
- **Role model at runtime:** Every workflow loads `GET /roles` from the AD API, so groups and OUs are not hard-coded in the workflow.
- **Correlation:** Every AD call sends `X-Correlation-Id: n8n:<workflow>:exec-<id>`. Each audit log entry can be traced back to an n8n execution.
- **Errors:** All workflows have `JML - Error Handler` set as their *error workflow*.

**Credentials** (generated from `.env`, type *Header Auth*)

| Name | ID | Header |
|---|---|---|
| JML AD API | `jmlAdApiCred0001` | `Authorization: Bearer <AD_API_TOKEN>` |
| JML Zammad API | `jmlZammadCred001` | `Authorization: Token token=<ZAMMAD_API_TOKEN>` |
| JML Webhook (gateway) | `jmlWebhookCred01` | `X-JML-Token: <JML_WEBHOOK_TOKEN>` |
| JML Zammad webhook (approvals) | `jmlZammadHook001` | `Authorization: Bearer <ZAMMAD_WEBHOOK_TOKEN>` |
| JML Grafana alerts | `jmlAlertHook0001` | `Authorization: Bearer <ALERT_WEBHOOK_TOKEN>` |

---

## 1. Joiner

```mermaid
flowchart LR
    A[Webhook Joiner] --> B[AD: Load role model] --> C[Validate & RBAC] --> D{valid?}
    D -- no --> R400[Respond 400]
    D -- yes --> E[AD: Find free username] --> F[AD: Create account] --> G[Check result] --> H{new?}
    H -- no --> R409[Respond 409]
    H -- yes --> I[AD: Assign groups] --> J[Build ticket content] --> K[Zammad: Onboarding ticket]
    K --> L[Zammad: Internal note password link] --> R201[Respond 201] --> M{start in future?}
    M -- yes --> N[Wait until start date 07:00] --> O[AD: Enable account] --> P[Zammad: Note]
```

**Input**

```json
{
  "employeeId": "P-10042",
  "firstName": "Jürgen",
  "lastName": "Müller-Lüdenscheidt",
  "department": "Sales",
  "jobTitle": "Account Manager",
  "startDate": "2026-01-05",
  "managerEmail": "head.of.sales@lab.internal"
}
```

**Logic**

1. **Username:** derived by the AD API (`GET /usernames/available?givenName=&surname=`): `firstname.lastname` in lower case, German umlauts transliterated (ä→ae, ß→ss), other accents stripped, spaces in double names become `-`, max. 20 characters (`sAMAccountName`). If the name is taken: `name2`, `name3` and so on, still within 20 characters. Covered by [`tests/test_usernames.py`](../tests/test_usernames.py).
2. **Birthright groups:** `baselineGroups` + the department's groups + groups whose key appears in the job title (e.g. "Team Lead", "Head of"). **Privileged groups are left out** and listed in the ticket; they need an [approval](approval.md).
3. **Account:** created in the department's OU with a random 20-character initial password and *must change password at next logon*. The AD API puts the password into Password Pusher and only returns a **one-time link**, which n8n writes into an internal ticket note ([password-handover.md](password-handover.md)).
4. **Idempotency:** If the `employeeId` already exists, the workflow answers `409` and changes nothing. Repeated webhooks never create duplicate accounts.
5. **Start date in the future:** The account is created **disabled**. A *Wait* node waits until the start date at 07:00 and then enables it. The execution stays stored in the n8n database until then.

**Responses**

| Code | Body |
|---|---|
| `201` | `{status:"created", username, mail, enabled, activateAt, groups, privilegedNotGranted, ticket:{id, number}}` (no password, no link) |
| `400` | `{status:"rejected", errors:[...]}` |
| `409` | `{status:"exists", username}` |
| `500` | Failure during the run, plus an error ticket in Zammad |

---

## 2. Mover

```mermaid
flowchart LR
    A[Webhook Mover] --> B[Role model] --> C[AD: Read user] --> D[Validate & access diff] --> E{valid?}
    E -- no --> RE[Respond 400/403/404]
    E -- yes --> F[AD: Move to new OU] --> G[AD: Update attributes] --> H[AD: Adjust groups] --> I[Ticket content] --> J[Zammad: Move ticket] --> P{privileged?}
    P -- yes --> Q[Approval request] --> T[Zammad: Approval ticket] --> R[Respond 200]
    P -- no --> R
```

**Input**

```json
{
  "username": "juergen.mueller-lued",
  "newDepartment": "IT",
  "newJobTitle": "Team Lead Service Desk",
  "effectiveDate": "2027-01-01",
  "managerEmail": "head.of.it@lab.internal"
}
```

**Access diff (the core of the mover process)**

```
Target = birthright(new department, new title)
Current = current groups of the account
Add    = Target − Current − privileged          ← privileged: approval ticket instead
Remove = (Current ∩ managed groups) − Target   ← old access is REVOKED
Review = Current − managed groups              ← manually granted groups: report only
```

This prevents access from piling up across department changes (*privilege creep*). The workflow does not remove groups outside the role model itself. They show up in the ticket as an access review item.

Rejected: unknown user (`404`), accounts outside `OU=Lab` (`403`, e.g. `Administrator`), and disabled accounts.

**Response `200`:** `{status:"moved", username, ou, added, removed, unmanagedForReview, pendingApproval: null | {groups, ticket}, ticket}`

**Privileged groups** (e.g. job title *System Administrator* → `GG_Server_Admins`) are not granted here. The mover files a request in the Zammad group `IT-Approvals`; see [4. Access approval](#4-access-approval).

> `effectiveDate` is recorded in the ticket, but the move runs immediately. For a later cut-off date, add a *Wait* node as in the joiner.

---

## 3. Leaver

```mermaid
flowchart LR
    A[Webhook Leaver] --> B[Role model] --> C[AD: Read user] --> D[Validate & schedule] --> E{valid?}
    E -- no --> RE[Respond error]
    E -- yes --> F[Ticket content] --> G[Zammad: Offboarding ticket] --> R[Respond 202] --> H{immediately?}
    H -- no --> W[Wait until last day 18:00] --> I
    H -- yes --> I[AD: Re-read user]
    I --> J[Set random password] --> K[Disable account] --> L[Remove all groups] --> M[Set description] --> N[Move to disabled OU] --> V[Verify lock] --> Z[Zammad: Note]
```

**Input**

```json
{
  "username": "juergen.mueller-lued",
  "lastDay": "2027-01-31",
  "reason": "Resignation",
  "immediate": true,
  "managerEmail": "head.of.it@lab.internal"
}
```

- With `immediate: true` (dismissal, security incident) or a `lastDay` of today or earlier, the lock runs **immediately** and the ticket gets priority *high*.
- Otherwise the workflow waits until `lastDay` at 18:00 and **re-reads** the user afterwards, because groups may have changed in the meantime.
- **Order:** The password is reset *before* the account is disabled, because `samba-tool setpassword` re-enables a disabled account (see [Security → Lessons learned](security.md#lessons-learned)).
- **Verification:** The node *Verify lock* checks at the end that the account is disabled, has no groups and is in the right OU. If anything is off, it fails, and a high-priority error ticket is created.
- The account is **not deleted**. It stays disabled in `OU=Disabled` for the retention period and for traceability.

**Response `202`:** `{status:"processing"|"scheduled", username, effectiveAt, ticket}`

---

## 0. Error handler

The Error Trigger creates a Zammad ticket with priority *3 high* and the tag `error`. It contains the workflow, the execution ID, the last node and the error message, with the warning that the identity change may be incomplete (e.g. an account without groups).

> In n8n 3 and later the error workflow must be **published** as well, otherwise it is not called. `n8n-import` takes care of that.

Test: `docker compose stop samba-dc`, call the joiner, then `docker compose start samba-dc`.

---

## 4. Access approval

```mermaid
flowchart LR
    A[Zammad trigger: state approved/rejected] --> B[Role model] --> C[Zammad: service account] --> D[Approval ticket] --> E[Articles] --> F[History]
    F --> G[Parse request & decider] --> H[Zammad: decider] --> I[Four-eyes check] --> J{approved?}
    J -- yes --> K[AD: Grant privileged groups + approval] --> L[Zammad: Note granted]
    J -- no --> M[Zammad: Note rejected]
```

Triggered by Zammad when an agent sets a ticket in `IT-Approvals` to **approved** or **rejected**. The workflow trusts only requests written by the n8n service account, takes the decider from the ticket history and refuses (error ticket, nothing granted) if the decider is not on `approvers`, is the requester, or is the automation account. The AD API checks the approval reference again. Details: [approval.md](approval.md).

---

## 5. Security alert

```mermaid
flowchart LR
    A[Grafana alert webhook] --> B[Build alert ticket] --> C[Zammad: Security ticket]
```

Receives Grafana alerts (profile `siem`) and creates one high-priority ticket per firing alert in `IT-Security`, with a triage checklist. Resolved notifications are ignored. Details: [detection.md](detection.md).
