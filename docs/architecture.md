# Architecture

## Overview

```mermaid
flowchart LR
    HR["HR system<br/>(curl / script)"] -- "HTTPS + HMAC + timestamp" --> GW["webhook gateway :8443<br/>TLS, HMAC, replay, rate limit"]
    GW -- "X-JML-Token (internal)" --> WH

    subgraph n8n["n8n (automation)"]
        WH[Webhooks<br/>joiner / mover / leaver] --> WF[JML workflows]
        WF -. failure .-> EH[Error handler]
        AP[Access approval]
        SA[Security alert]
    end

    subgraph dc["samba-dc (identity)"]
        API["AD API :8000<br/>bearer token, allowlist,<br/>four-eyes, audit"] --> ST[samba-tool / ldb]
        ST --> AD[(Samba AD<br/>LAB.INTERNAL)]
    end

    PW["Password Pusher :5100<br/>one-time links"]

    subgraph zm["Zammad (ticketing)"]
        ZN[nginx :8080] --> ZR[railsserver] --> ZDB[(PostgreSQL)]
    end

    subgraph siem["siem profile"]
        AL[Alloy] --> LK[(Loki)] --> GF[Grafana<br/>alert rules]
    end

    WF -- "Bearer AD_API_TOKEN" --> API
    API -- "password (API token)" --> PW
    WF -- "Token (agent n8n-automation)" --> ZN
    EH --> ZN
    ZN -- "trigger: approved/rejected" --> AP --> API
    AD -- "JSON audit (LDAP/RPC changes)" --> AL
    API -- "audit log" --> AL
    GF -- "alert webhook" --> SA --> ZN
    CFG[[config/role-mapping.json]] -. read-only .-> API
```

## Containers

| Service | Image | Purpose | Networks |
|---|---|---|---|
| `samba-dc` | custom build (`samba/`) | Samba AD DC + AD API | `jml` |
| `webhook-gateway` | custom build (`proxy/`, nginx + njs) | TLS, HMAC check, replay cache, rate limit for the HR webhooks | `jml` |
| `pwpush`, `pwpush-init` | `pglombardo/pwpush:2.20.0` | One-time links for initial passwords; init creates the API account | `jml` |
| `n8n` | `n8nio/n8n:3.7.4` | Workflow engine | `n8n`, `jml` |
| `n8n-postgres` | `postgres:17-alpine` | n8n database | `n8n` |
| `n8n-import` | `n8nio/n8n` (one-shot) | Import credentials and workflows | `n8n` |
| `zammad-*` | `zammad/zammad:7.3` | Helpdesk (railsserver, scheduler, websocket, nginx) | `zammad`, `jml` |
| `zammad-init` | `zammad/zammad` (one-shot) | DB migration | `zammad`, `jml` |
| `zammad-bootstrap` | `zammad/zammad` (one-shot) | Admin, group, service agent, token | `zammad`, `jml` |
| `zammad-postgresql`, `-redis`, `-memcached` | official images | Zammad backends | `zammad` |
| `zammad-lite` | custom build (`lite/`), profile `lite` | Zammad stand-in (network alias `zammad-nginx`) | `jml` |
| `loki`, `alloy`, `grafana` | Grafana images, profile `siem` | Log storage, log shipping, dashboard + alert rules | `siem` (+ `jml` for Grafana) |

**Profiles:** all Zammad containers belong to `full`, the stand-in to `lite`, the detection stack to `siem`. `COMPOSE_PROFILES` in `.env` selects them.

**Network segmentation:** The databases live in their own networks. The AD API is only reachable on the `jml` network and is not published on the host. All published ports are bound to `127.0.0.1`.

## Start order

```mermaid
flowchart TD
    zp[zammad-postgresql/redis/memcached healthy] --> zi[zammad-init] --> zb[zammad-bootstrap]
    zp --> zr[zammad-railsserver healthy] --> zn[zammad-nginx]
    np[n8n-postgres healthy] --> ni[n8n-import] --> n8n
    sd[samba-dc healthy] --> n8n --> gw[webhook-gateway]
    pi[pwpush-init] --> pw[pwpush]
```

`n8n-import` is idempotent. A marker in the `n8n-data` volume prevents changes made in the UI from being overwritten on every restart.

### n8n 3.x specifics

- n8n 3 only creates its data encryption key (key rotation) on the first `n8n start`. `import:credentials` fails before that with "No active encryption key found". The import therefore starts n8n briefly and imports afterwards.
- `import:workflow --activeState=fromJson` only works in queue/multi-main mode. In regular mode the workflows are imported inactive and then activated with `n8n publish:workflow --id=…`.
- The error workflow must be **published** as well, otherwise n8n does not call it.

## Why an AD API instead of the n8n LDAP node?

n8n has an LDAP node, but it is not enough for AD account management:

1. **Passwords:** AD expects `unicodePwd` as a UTF-16LE binary value over an encrypted connection. The LDAP node only sends strings.
2. **Least privilege:** With the LDAP node, n8n would need an account with write access to AD. If n8n is compromised, the whole directory is affected.
3. **Guardrails:** The API enforces rules that could otherwise be clicked away in n8n at any time: managed OU only, allowlisted groups only, audit log.

The API is deliberately small (about 500 lines, Python standard library only, no dependencies) and calls `samba-tool` without a shell. In a real environment it corresponds to a provisioning service or an IGA connector, e.g. Microsoft Entra provisioning, SailPoint or midPoint.

## Directory model

```
DC=lab,DC=internal
└── OU=Lab                       ← managed base (anything outside is off-limits)
    ├── OU=Employees
    │   ├── OU=IT
    │   ├── OU=Sales
    │   ├── OU=Finance
    │   └── OU=HR
    ├── OU=Groups                ← GG_* (global groups from role-mapping.json)
    └── OU=Disabled              ← leavers until deletion
```

| Attribute | Source |
|---|---|
| `sAMAccountName` / CN | `firstname.lastname`, transliterated, max. 20 characters, suffix on collision |
| `userPrincipalName` | `<username>@lab.internal` |
| `employeeID` | Employee ID, key for idempotency |
| `department`, `title` | From the HR payload, updated on a move |
| `description` | Leaver: `Left <date> \| Zammad #<no> \| via n8n` |

## Zammad

- The group **IT-Onboarding** receives all JML tickets.
- The ticket **customer** is the manager (`managerEmail`, created automatically via `guess:`), so they can follow the process.
- **IT-Approvals** holds four-eyes requests; the ticket states `approved`/`rejected` and a trigger call the approval workflow ([approval.md](approval.md)). **IT-Security** receives detection alerts.
- The technical user **n8n-automation** only has the *Agent* role: full access to *IT-Onboarding* and *IT-Security*, only `create` + `read` in *IT-Approvals*. Its token only has the `ticket.agent` permission.
- Internal articles (`internal: true`) are not visible to customers. The one-time password link is stored there, never the password.
