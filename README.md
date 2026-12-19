# JML Lab: Onboarding Automation with n8n, Samba AD and Zammad

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![n8n](https://img.shields.io/badge/n8n-3.7-EA4B71?logo=n8n&logoColor=white)
![Samba AD](https://img.shields.io/badge/Samba-AD%20DC-4A7DB5)
![Zammad](https://img.shields.io/badge/Zammad-7.3-F37D2A)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

🇩🇪 [Deutsche Version](README.de.md)

A complete lab for the **identity lifecycle (Joiner – Mover – Leaver)** that runs locally with Docker:

- **n8n** orchestrates the processes (workflows stored as JSON in this repo)
- **Samba AD** stands in for a real Active Directory (accounts, OUs, groups)
- **Zammad** gets a ticket with a checklist for every event
- a lean **AD API** in front of Samba means n8n needs **no domain admin rights**

```
HR system (curl/script) ──► n8n webhook ──► AD API ──► Samba AD
                                │
                                └──────────► Zammad (tickets)
```

| Event | What happens automatically |
|---|---|
| **Joiner** | Derive username, create account (idempotent), birthright groups by department, onboarding ticket + internal password note, account stays disabled until the start date |
| **Mover** | Move OU, update attributes, **revoke old access**, grant new access, ticket with access diff |
| **Leaver** | Ticket; immediately or on the last day at 18:00: random password, disable account, remove all groups, move to `OU=Disabled`, verify the result |
| **Error** | Every failure creates a high-priority ticket (no half-finished identities) |

More: [Architecture](docs/architecture.md) · [Workflows](docs/workflows.md) · [Security](docs/security.md) · [AD API](docs/ad-api.md)

## Screenshots

**Joiner in n8n:** validation, account creation, birthright groups, Zammad ticket. Unused branches (400, 409, wait for start date) stay grey.

![Joiner workflow in n8n after a successful run](docs/images/n8n-joiner.webp)

**Leaver in n8n:** random password, disable, remove all groups, move, then *Verify lock* checks the end state.

![Leaver workflow in n8n after a successful run](docs/images/n8n-leaver.webp)

| Zammad: onboarding ticket with checklist | Samba AD: account after the leaver |
|---|---|
| ![Onboarding ticket in Zammad with the initial password redacted](docs/images/zammad-onboarding-ticket.png) | ![Disabled account in OU=Disabled without group memberships](docs/images/ad-leaver-result.png) |

The initial password sits in an internal note that only agents can see (redacted in the screenshot). That is a lab shortcut: in production, passwords do not belong in tickets. Store the initial password in a **password manager** instead (e.g. a one-time share or a personal vault entry for the new employee) and only reference it in the ticket. See [docs/security.md](docs/security.md#known-limitations-deliberate-in-the-lab).

After the leaver, the account is disabled (`userAccountControl: 514`), sits in `OU=Disabled`, references the offboarding ticket and has no `memberOf` entries left.

---

## Requirements

- Docker Desktop (Windows/macOS) or Docker Engine + Compose v2 (Linux)
- about **6 GB of free RAM** (Zammad uses most of it) and about 5 GB of disk space
- free on 127.0.0.1: port `5678` (n8n), `8080` (Zammad), `636` (LDAPS). The host ports can be changed in `.env`.

## Quick start

**1. Generate secrets** (creates `.env` with random values):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init-env.ps1
```

```bash
./scripts/init-env.sh        # Linux/macOS
```

**2. Start the lab** (the first start takes 2–6 minutes):

```powershell
docker compose up -d --build
```

This happens automatically:

1. Samba provisions the domain `LAB.INTERNAL`, and the AD API creates the OUs and groups from [`config/role-mapping.json`](config/role-mapping.json).
2. Zammad is initialized. `zammad-bootstrap` creates the admin, the group `IT-Onboarding`, a technical agent and the API token.
3. `n8n-import` imports the credentials and workflows and publishes the workflows.

Check the status (everything `healthy`/`running`; `*-init`, `*-bootstrap` and `n8n-import` show `Exited (0)`):

```powershell
docker compose ps -a
```

**3. Open the web UIs**

| Service | URL | Login |
|---|---|---|
| n8n | http://localhost:5678 | Create an owner account on first visit |
| Zammad | http://localhost:8080 | `ZAMMAD_ADMIN_EMAIL` / `ZAMMAD_ADMIN_PASSWORD` from `.env` |

**4. Run a JML cycle**

```powershell
powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1
```

```bash
./scripts/test-jml.sh        # or: ./scripts/test-jml.sh joiner
```

Expected responses: `201 created` → `200 moved` → `202 processing`. Afterwards Zammad has three tickets in the group *IT-Onboarding*.

> Running the joiner a second time returns `409 exists`. That is intended: the employee ID already exists, so nothing is created twice. Change `employeeId` and the name in `samples/joiner.json` to create another account.

## Calling the webhooks

All webhooks require the header `X-JML-Token` (the value of `JML_WEBHOOK_TOKEN` in `.env`) and a **POST** request. Opening the URL in a browser sends a GET and returns 404.

```bash
curl -X POST http://localhost:5678/webhook/jml/joiner \
  -H "Content-Type: application/json" -H "X-JML-Token: <token>" \
  --data-binary @samples/joiner.json
```

| Endpoint | Required fields | Optional |
|---|---|---|
| `POST /webhook/jml/joiner` | `employeeId`, `firstName`, `lastName`, `department`, `startDate` (YYYY-MM-DD), `managerEmail` | `jobTitle` |
| `POST /webhook/jml/mover` | `username`, `newDepartment`, `managerEmail` | `newJobTitle`, `effectiveDate` |
| `POST /webhook/jml/leaver` | `username`, `lastDay`, `managerEmail` | `immediate` (bool), `reason` |

Valid departments: `IT`, `Sales`, `Finance`, `HR` (extend them in `config/role-mapping.json`). All details and response codes are in [docs/workflows.md](docs/workflows.md).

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

[`config/role-mapping.json`](config/role-mapping.json) is the single source for departments, OUs and groups. After editing it:

```powershell
docker compose restart samba-dc
```

The AD API creates new OUs and groups on start. n8n reads the model on every run via `GET /roles`.

## Project layout

```
docker-compose.yml          Full stack (13 containers)
.env.example                Template; .env is generated by scripts/init-env.*
config/role-mapping.json    RBAC model: department -> OU + groups
samba/                      Image: Samba AD DC + AD API (Python, no dependencies)
bootstrap/                  Zammad init (Ruby), n8n import (credentials + workflows)
workflows/                  Exported n8n workflows (JSON)
samples/                    Sample payloads for joiner/mover/leaver
scripts/                    init-env, test-jml, export-workflows (PowerShell + Bash)
docs/                       Architecture, workflows, security, AD API
```

## Operations and troubleshooting

| Problem | Fix |
|---|---|
| `port is already allocated` | Change the port in `.env` (`N8N_HOST_PORT`, `ZAMMAD_HOST_PORT`) |
| `n8n-import` exits with 1 | `docker compose logs n8n-import`, then run `docker compose up -d` again |
| Webhook returns `404` | You sent a GET (browser), or the workflow is not published: open it in n8n and click *Publish*, or run the re-import above |
| Webhook returns `500 Error in workflow` | Zammad has an error ticket. Details are in n8n under *Executions* |
| PowerShell: "running scripts is disabled" | Use `powershell -ExecutionPolicy Bypass -File …` as shown above |
| Samba does not start (xattr/ACL) | `samba-data` must stay a named volume (no bind mount on NTFS) |
| Zammad shows the setup wizard | `docker compose logs zammad-bootstrap`, then `docker compose up -d zammad-bootstrap` |

Reset everything (deletes **all** lab data):

```powershell
docker compose down -v
```

## Key takeaways

- **Automation needs guardrails, not just credentials.** n8n never gets AD write access. A small API enforces the managed OU, a group allowlist and an audit log, so a compromised workflow engine cannot grant `Domain Admins`.
- **"HTTP 200" is not proof.** `samba-tool setpassword` silently re-enabled a disabled leaver account. The leaver now verifies the actual end state and raises a ticket if anything is off ([details](docs/security.md#lessons-learned)).
- **Movers are the forgotten risk.** Revoking the old role's access on every department change is what prevents privilege creep.
- **Idempotency matters.** Webhooks get retried. Keying on the employee ID makes duplicate accounts impossible.
- **Infrastructure as code pays off.** One command builds the domain, the helpdesk and the workflows from scratch, which made it easy to test every change on a clean system.

## Disclaimer

This is a **lab**, not a production setup: HTTP instead of HTTPS, a single domain controller, secrets in `.env`. What is missing for production is described in [docs/security.md](docs/security.md#from-lab-to-production). See also [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
