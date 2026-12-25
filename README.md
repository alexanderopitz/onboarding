# JML Lab: Onboarding Automation with n8n, Samba AD and Zammad

[![CI](https://github.com/alexanderopitz/onboarding/actions/workflows/ci.yml/badge.svg)](https://github.com/alexanderopitz/onboarding/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![n8n](https://img.shields.io/badge/n8n-3.7-EA4B71?logo=n8n&logoColor=white)
![Samba AD](https://img.shields.io/badge/Samba-AD%20DC-4A7DB5)
![Zammad](https://img.shields.io/badge/Zammad-7.3-F37D2A)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

🇩🇪 [Deutsche Version](README.de.md)

A complete lab for the **identity lifecycle (Joiner – Mover – Leaver)** that runs locally with Docker, built with security controls you would expect in production:

- **n8n** orchestrates the processes (workflows stored as JSON in this repo)
- **Samba AD** stands in for a real Active Directory (accounts, OUs, groups)
- **Zammad** gets a ticket with a checklist for every event
- a lean **AD API** in front of Samba means n8n needs **no domain admin rights**
- a **webhook gateway** checks HMAC signatures, timestamps, replays and rate limits over TLS
- **Password Pusher** hands over initial passwords as one-time links
- **Loki + Grafana** detect identity changes that bypass the workflow

![End-to-end test run: 36 checks from webhook security to detection](docs/images/e2e-demo.svg)

```
HR system ──HTTPS + HMAC──► webhook gateway ──► n8n ──► AD API ──► Samba AD ──audit──► Loki/Grafana
                                                 │         └──► Password Pusher (one-time link)  │
                                                 └──► Zammad (tickets, approvals) ◄──── alerts ──┘
```

| Event | What happens automatically |
|---|---|
| **Joiner** | Derive username (umlauts, collisions, 20-char limit), create account (idempotent), birthright groups by department, onboarding ticket + **one-time password link**, account stays disabled until the start date |
| **Mover** | Move OU, update attributes, **revoke old access**, grant new access, ticket with access diff. **Privileged groups** wait for a **four-eyes approval** in Zammad |
| **Leaver** | Ticket; immediately or on the last day at 18:00: random password, disable account, remove all groups, move to `OU=Disabled`, verify the result |
| **Approval** | Approver sets the ticket to *approved*: n8n checks approver list and approver ≠ requester, then grants the group |
| **Detection** | Group or account change **outside** the workflow (e.g. directly via LDAP) → Grafana alert → security ticket |
| **Error** | Every failure creates a high-priority ticket (no half-finished identities) |

More: [Architecture](docs/architecture.md) · [Workflows](docs/workflows.md) · [Security](docs/security.md) · [Approval](docs/approval.md) · [Detection](docs/detection.md) · [Password handover](docs/password-handover.md) · [AD API](docs/ad-api.md)

## Screenshots

**Joiner in n8n:** validation, username from the AD API, account creation, birthright groups, Zammad ticket with the one-time password link. Unused branches (400, 409, wait for start date) stay grey.

![Joiner workflow in n8n after a successful run](docs/images/n8n-joiner.png)

**Leaver in n8n:** random password, disable, remove all groups, move, then *Verify lock* checks the end state.

![Leaver workflow in n8n after a successful run](docs/images/n8n-leaver.png)

| Zammad: onboarding ticket with one-time password link | Samba AD: account after the leaver |
|---|---|
| ![Onboarding ticket in Zammad: groups, checklist and an internal note that only holds a one-time password link](docs/images/zammad-onboarding-ticket.png) | ![Disabled account in OU=Disabled without group memberships](docs/images/ad-leaver-result.png) |

The internal note only holds a **one-time link** from Password Pusher (token redacted in the screenshot): it works for one view and expires after 3 days.

| One-time link, first view (password redacted) | The same link a second time |
|---|---|
| ![Password Pusher page: the blurred password, "0 more views (this is the last view)"](docs/images/pwpush-one-time-view.png) | ![Password Pusher page: "this secret link has expired"](docs/images/pwpush-expired.png) |

 The password itself never reaches n8n or Zammad. See [docs/password-handover.md](docs/password-handover.md), which also shows the passwordless way with an Entra Temporary Access Pass. After the leaver, the account is disabled (`userAccountControl: 514`), sits in `OU=Disabled`, references the offboarding ticket and has no `memberOf` entries left.

**Four-eyes approval:** the job title *System Administrator* would grant `GG_Server_Admins`. The mover grants the normal groups, revokes the old ones and files an approval request instead. Once someone on the approver list (and not the requester) sets it to *approved*, the group is granted and the move ticket documents who approved it.

| Approval request in IT-Approvals | Move ticket after the approval |
|---|---|
| ![Approval ticket in Zammad: user, requested group, requester, move ticket](docs/images/zammad-approval-request.png) | ![Move ticket: added and revoked groups, waiting for approval, then a note that the privileged group was granted after four-eyes approval](docs/images/zammad-move-approved.png) |

**Mover in n8n:** move, attributes, group diff, move ticket, then *Privileged groups requested?* branches to the approval ticket.

![Mover workflow in n8n: the privileged branch creates an approval ticket](docs/images/n8n-mover.png)

**Access approval in n8n:** started by the Zammad trigger. It reads ticket, articles and history, checks the four-eyes rule and grants the group through the AD API.

![Access approval workflow in n8n after an approved request](docs/images/n8n-approval.png)

**Detection:** an admin adds a group member and disables an account directly via LDAP, past the workflow. Grafana sees both in Samba's audit log and n8n opens a high-priority ticket per alert.

| Security ticket in IT-Security | Grafana: workflow changes vs. changes outside the workflow |
|---|---|
| ![Security alert ticket in Zammad with rule, time and triage checklist](docs/images/zammad-security-alert.png) | ![Grafana dashboard: AD API changes on the left, out-of-band Samba changes with user SID and source address on the right](docs/images/grafana-detection.png) |

---

## Requirements

- Docker Desktop (Windows/macOS) or Docker Engine + Compose v2 (Linux)
- RAM and disk depend on the profile (`COMPOSE_PROFILES` in `.env`):

| Profile | What runs | Free RAM |
|---|---|---|
| `full` (default) | everything incl. Zammad (16 containers) | ~3 GB |
| `full,siem` | plus Loki, Alloy, Grafana (19 containers) | ~3.3 GB |
| `lite` | a tiny Zammad stand-in instead of Zammad (8 containers); tickets at `http://localhost:8080`, no approvals | ~1.2 GB |
| `lite,siem` | lite plus detection | ~1.5 GB |

- free on 127.0.0.1: `8443` (webhook gateway), `5678` (n8n), `8080` (Zammad), `5100` (Password Pusher), `3000` (Grafana, `siem`), `636` (LDAPS). The host ports can be changed in `.env`.

## Quick start

**1. Generate secrets** (creates `.env` with random values):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init-env.ps1
```

```bash
./scripts/init-env.sh        # Linux/macOS
```

**2. Choose a profile** (optional): `COMPOSE_PROFILES=full` is the default in `.env`. Use `lite` on a machine with little RAM, add `,siem` for detection.

**3. Start the lab** (the first start takes 2–6 minutes):

```powershell
docker compose up -d --build
```

This happens automatically:

1. Samba provisions the domain `LAB.INTERNAL`, and the AD API creates the OUs and groups from [`config/role-mapping.json`](config/role-mapping.json).
2. Zammad is initialized. `zammad-bootstrap` creates the admin, the groups `IT-Onboarding`, `IT-Approvals` and `IT-Security`, a technical agent, the API token and the approval trigger.
3. `pwpush-init` prepares Password Pusher with an API token for the AD API.
4. `n8n-import` imports the credentials and workflows and publishes the workflows.
5. The webhook gateway creates a self-signed TLS certificate.

Check the status (everything `healthy`/`running`; `*-init`, `*-bootstrap` and `n8n-import` show `Exited (0)`):

```powershell
docker compose ps -a
```

**4. Open the web UIs**

| Service | URL | Login |
|---|---|---|
| n8n | http://localhost:5678 | Create an owner account on first visit |
| Zammad | http://localhost:8080 | `ZAMMAD_ADMIN_EMAIL` / `ZAMMAD_ADMIN_PASSWORD` from `.env` |
| Grafana (`siem`) | http://localhost:3000 | `admin` / `GRAFANA_ADMIN_PASSWORD` from `.env` |
| Password Pusher | http://localhost:5100 | no login; only opens one-time links |

**5. Run a JML cycle**

```powershell
powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1
```

```bash
./scripts/test-jml.sh        # or: ./scripts/test-jml.sh joiner
```

Expected responses: `201 created` → `200 moved` → `202 processing`. Afterwards Zammad has three tickets in the group *IT-Onboarding*.

**6. Run the full end-to-end test** (the same one CI runs, 36 checks):

```bash
./scripts/e2e-test.sh
```

On Windows run it in Git Bash. It covers webhook security, all three JML events, the approval flow and detection, depending on the active profiles.

> Running the joiner a second time returns `409 exists`. That is intended: the employee ID already exists, so nothing is created twice. Change `employeeId` and the name in `samples/joiner.json` to create another account.

## Calling the webhooks

The HR system sends **signed** requests to the gateway at `https://localhost:8443`. Each request needs two headers:

- `X-JML-Timestamp`: Unix time in seconds (at most 5 minutes off)
- `X-JML-Signature`: `v1=` + hex HMAC-SHA256 with `JML_HMAC_SECRET` over `<timestamp>.<path>.<raw body>`

```bash
ts=$(date +%s); path=/webhook/jml/joiner
sig=$({ printf '%s.%s.' "$ts" "$path"; cat samples/joiner.json; } | openssl dgst -sha256 -hmac "$JML_HMAC_SECRET" | sed 's/^.*= //')
curl --cacert certs/webhook-gateway.crt -H 'Content-Type: application/json' \
  -H "X-JML-Timestamp: $ts" -H "X-JML-Signature: v1=$sig" \
  --data-binary @samples/joiner.json "https://localhost:8443$path"
```

`scripts/test-jml.*` do exactly this and copy the lab certificate to `certs/` (pinned, not ignored). Unsigned, old, tampered or replayed requests never reach n8n; see [docs/security.md](docs/security.md#webhook-gateway-hr-system---n8n).

| Endpoint | Required fields | Optional |
|---|---|---|
| `POST /webhook/jml/joiner` | `employeeId`, `firstName`, `lastName`, `department`, `startDate` (YYYY-MM-DD), `managerEmail` | `jobTitle` |
| `POST /webhook/jml/mover` | `username`, `newDepartment`, `managerEmail` (= requester for approvals) | `newJobTitle`, `effectiveDate` |
| `POST /webhook/jml/leaver` | `username`, `lastDay`, `managerEmail` | `immediate` (bool), `reason` |

Valid departments: `IT`, `Sales`, `Finance`, `HR` (extend them in `config/role-mapping.json`). The job title *System Administrator* maps to the privileged group `GG_Server_Admins` and triggers the [approval flow](docs/approval.md) (`samples/mover-privileged.json`). All details and response codes are in [docs/workflows.md](docs/workflows.md).

## Checking the result in AD

```powershell
docker compose exec samba-dc samba-tool user list
docker compose exec samba-dc samba-tool user show juergen.mueller-lued
docker compose exec samba-dc samba-tool group listmembers GG_Sales
docker compose exec samba-dc tail -n 20 /var/log/jml/audit.log
```

For a graphical view use an LDAP browser such as Apache Directory Studio: `ldaps://localhost:636`, bind user `Administrator@lab.internal`, password `SAMBA_ADMIN_PASSWORD`, base DN `DC=lab,DC=internal`, accept the self-signed certificate.

## Changing and exporting workflows

1. Edit the workflow in n8n, then save and publish it.
2. Export it (sanitized, without owner data and timestamps):

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/export-workflows.ps1
   ```

   ```bash
   ./scripts/export-workflows.sh
   ```

3. Review `git diff workflows/` and commit.

The import only runs on the first start so that changes made in the UI are kept. To load the workflows from the repo again:

```powershell
$env:N8N_FORCE_REIMPORT="true"; docker compose up -d --force-recreate n8n-import; docker compose restart n8n
```

```bash
N8N_FORCE_REIMPORT=true docker compose up -d --force-recreate n8n-import && docker compose restart n8n
```

## Adapting the role model

[`config/role-mapping.json`](config/role-mapping.json) is the single source for departments, OUs, groups, privileged groups and approvers. After editing it:

```powershell
docker compose restart samba-dc
```

The AD API creates new OUs and groups on start. n8n reads the model on every run via `GET /roles`.

## Project layout

```
docker-compose.yml          Full stack with profiles full / lite / siem
.env.example                Template; .env is generated by scripts/init-env.*
config/role-mapping.json    RBAC model: department -> OU + groups, privileged groups, approvers
samba/                      Image: Samba AD DC + AD API (Python, no dependencies)
proxy/                      Image: webhook gateway (nginx + njs: TLS, HMAC, replay, rate limit)
lite/                       Image: Zammad stand-in for the lite profile
monitoring/                 Loki, Alloy, Grafana (dashboard + detection rules)
bootstrap/                  Zammad, Password Pusher and n8n bootstrap
workflows/                  Exported n8n workflows (JSON)
samples/                    Sample payloads for joiner/mover/leaver
scripts/                    init-env, test-jml, e2e-test, wait-ready, export-workflows
tests/                      pytest: username derivation, AD API security rules, lite stand-in
.github/workflows/ci.yml    Lint, unit tests, Trivy, end-to-end test of the whole stack
docs/                       Architecture, workflows, security, approval, detection, password handover, AD API
```

## Continuous integration

Every push runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

| Job | What it does |
|---|---|
| Lint | ruff (incl. bandit rules), hadolint, shellcheck, gitleaks over the whole history, JSON/compose/njs syntax |
| Unit tests | pytest: username derivation (umlauts, double names, collisions, 20-char limit), AD API security rules (allowlist, managed OU, four-eyes, the leaver re-enable bug, no passwords in the audit log) |
| Image scan | Trivy on the three own images (results in the Security tab, fails on fixable CRITICAL) and on the configuration |
| End-to-end | Starts the **complete** stack on the runner (`full,siem`: 19 containers, and `lite`), runs `scripts/e2e-test.sh`, uploads all logs as an artifact (secrets masked) |

The scanner images are pinned by digest.

## Operations and troubleshooting

| Problem | Fix |
|---|---|
| `port is already allocated` | Change the port in `.env` (`WEBHOOK_HOST_PORT`, `N8N_HOST_PORT`, `ZAMMAD_HOST_PORT`, `PWPUSH_HOST_PORT`, `GRAFANA_HOST_PORT`) |
| Webhook returns `401` | Signature wrong: check `JML_HMAC_SECRET`, the clock (±5 min), and sign the exact bytes you send, including the path |
| Webhook returns `409` with `"rejected"` | The same signed request was sent twice (replay protection). Sign it again |
| Approval does nothing | Only in the `full` profile. The approver must be in `approvers` and must not be the requester (see the error ticket) |
| Upgrading an older checkout | Run `scripts/init-env.*` on a copy, or add the new `CHANGE_ME` keys of `.env.example` to your `.env` |
| `n8n-import` exits with 1 | `docker compose logs n8n-import`, then run `docker compose up -d` again |
| Webhook returns `404`/`405` | You sent a GET (browser), used port 5678 instead of the gateway, or the workflow is not published: open it in n8n and click *Publish*, or run the re-import above |
| Webhook returns `500 Error in workflow` | Zammad has an error ticket. Details are in n8n under *Executions* |
| PowerShell: "running scripts is disabled" | Use `powershell -ExecutionPolicy Bypass -File …` as shown above |
| Samba does not start (xattr/ACL) | `samba-data` must stay a named volume (no bind mount on NTFS) |
| Zammad shows the setup wizard | `docker compose logs zammad-bootstrap`, then `docker compose up -d zammad-bootstrap` |

Reset everything (deletes **all** lab data):

```powershell
docker compose down -v
```

## Key takeaways

- **Automation needs guardrails, not just credentials.** n8n never gets AD write access. A small API enforces the managed OU, a group allowlist, the four-eyes rule for privileged groups and an audit log, so a compromised workflow engine cannot grant `Domain Admins`.
- **The automation must be the only path.** The AD API writes locally, so every change in Samba's network audit log bypassed the process. That one invariant gives a detection rule without false positives.
- **Secrets should not travel.** The initial password goes from the AD API straight into a one-time link; n8n, Zammad and the logs never see it.
- **"HTTP 200" is not proof.** `samba-tool setpassword` silently re-enabled a disabled leaver account. The leaver now verifies the actual end state and raises a ticket if anything is off ([details](docs/security.md#lessons-learned)).
- **Movers are the forgotten risk.** Revoking the old role's access on every department change is what prevents privilege creep.
- **Idempotency matters.** Webhooks get retried. Keying on the employee ID makes duplicate accounts impossible.
- **Infrastructure as code pays off.** One command builds the domain, the helpdesk and the workflows from scratch, and CI does exactly that on every push before running 36 end-to-end checks.

## Disclaimer

This is a **lab**, not a production setup: self-signed TLS only at the gateway, a single domain controller, secrets in `.env`. What is missing for production is described in [docs/security.md](docs/security.md#from-lab-to-production). See also [SECURITY.md](SECURITY.md).

## How this was built

Most of the code and the workflows were written with the help of AI assistants. I defined the requirements, made the architecture decisions, tested the result and reviewed parts of the code.

- **Automated tests:** unit tests, image scans and an end-to-end test of the running lab
- **Tested by hand:** in the lab on my own PC
- **Not tested:** production use

## License

[MIT](LICENSE)
