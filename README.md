# JML-Lab: Onboarding-Automation mit n8n, Samba AD und Zammad

Ein komplettes, lokal lauffähiges Lab für den **Identity-Lifecycle (Joiner – Mover – Leaver)**:

- **n8n** orchestriert die Prozesse (Workflows als JSON im Repo)
- **Samba AD** ersetzt ein echtes Active Directory (Konten, OUs, Gruppen)
- **Zammad** bekommt für jeden Vorgang ein Ticket mit Checkliste
- eine schlanke **AD-API** vor Samba sorgt dafür, dass n8n **keine Domain-Admin-Rechte** braucht

```
HR-System (curl/Script) ──► n8n Webhook ──► AD-API ──► Samba AD
                                │
                                └──────────► Zammad (Tickets)
```

| Vorgang | Was passiert automatisch |
|---|---|
| **Joiner** | Benutzername ableiten, Konto anlegen (idempotent), Birthright-Gruppen nach Abteilung, Onboarding-Ticket + interne Passwort-Notiz, Konto bleibt bis zum Starttag deaktiviert |
| **Mover** | OU-Wechsel, Attribute, **alte Rechte entziehen**, neue vergeben, Ticket mit Rechte-Diff |
| **Leaver** | Ticket, sofort oder am letzten Tag 18:00: Passwort zufällig setzen, Konto sperren, alle Gruppen entfernen, nach `OU=Deaktiviert`, Ergebnis prüfen |
| **Fehler** | Jeder Fehler erzeugt ein Ticket mit hoher Priorität (keine halbfertigen Identitäten) |

Mehr dazu: [Architektur](docs/architektur.md) · [Workflows](docs/workflows.md) · [Security](docs/security.md) · [AD-API](docs/ad-api.md)

---

## Voraussetzungen

- Docker Desktop (Windows/macOS) oder Docker Engine + Compose v2 (Linux)
- ca. **6 GB freier RAM** (Zammad belegt den größten Teil), ca. 5 GB Speicherplatz
- frei auf 127.0.0.1: Port `5678` (n8n), `8080` (Zammad), `636` (LDAPS). Die Host-Ports lassen sich in der `.env` ändern.

## Schnellstart

**1. Secrets erzeugen** (legt `.env` mit Zufallswerten an):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init-env.ps1
```

```bash
./scripts/init-env.sh        # Linux/macOS
```

**2. Lab starten** (der erste Start dauert 3–6 Minuten):

```powershell
docker compose up -d --build
```

Dabei passiert automatisch:

1. Samba provisioniert die Domäne `LAB.INTERNAL` und die AD-API legt OUs und Gruppen aus [`config/role-mapping.json`](config/role-mapping.json) an.
2. Zammad wird initialisiert. `zammad-bootstrap` legt den Admin, die Gruppe `IT-Onboarding`, einen technischen Agenten und den API-Token an.
3. `n8n-import` importiert die Credentials und die Workflows und veröffentlicht die Workflows.

Status prüfen (alles `healthy`/`running`, `*-init`/`*-bootstrap`/`n8n-import` mit `Exited (0)`):

```powershell
docker compose ps -a
```

**3. Oberflächen öffnen**

| Dienst | URL | Login |
|---|---|---|
| n8n | http://localhost:5678 | Beim ersten Aufruf Owner-Konto anlegen |
| Zammad | http://localhost:8080 | `ZAMMAD_ADMIN_EMAIL` / `ZAMMAD_ADMIN_PASSWORD` aus `.env` |

**4. JML-Durchlauf testen**

```powershell
powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1
```

```bash
./scripts/test-jml.sh        # oder: ./scripts/test-jml.sh joiner
```

Erwartete Antworten: `201 created` → `200 moved` → `202 processing`. In Zammad stehen danach drei Tickets in der Gruppe *IT-Onboarding*.

## Webhooks aufrufen

Alle Webhooks erwarten den Header `X-JML-Token` (Wert `JML_WEBHOOK_TOKEN` aus `.env`).

```bash
curl -X POST http://localhost:5678/webhook/jml/joiner \
  -H "Content-Type: application/json" -H "X-JML-Token: <token>" \
  --data-binary @samples/joiner.json
```

| Endpoint | Pflichtfelder | Optional |
|---|---|---|
| `POST /webhook/jml/joiner` | `employeeId`, `firstName`, `lastName`, `department`, `startDate` (YYYY-MM-DD), `managerEmail` | `jobTitle` |
| `POST /webhook/jml/mover` | `username`, `newDepartment`, `managerEmail` | `newJobTitle`, `effectiveDate` |
| `POST /webhook/jml/leaver` | `username`, `lastDay`, `managerEmail` | `immediate` (bool), `reason` |

Gültige Abteilungen: `IT`, `Vertrieb`, `Finanzen`, `Personal` (erweiterbar in `config/role-mapping.json`). Details und alle Antwortcodes stehen in [docs/workflows.md](docs/workflows.md).

## Ergebnis im AD prüfen

```powershell
docker compose exec samba-dc samba-tool user list
docker compose exec samba-dc samba-tool user show juergen.mueller-lued
docker compose exec samba-dc samba-tool group listmembers GG_Vertrieb
docker compose exec samba-dc tail -n 20 /var/log/jml/audit.log
```

Grafisch geht es z. B. mit Apache Directory Studio: `ldaps://localhost:636`, Bind-DN `Administrator@lab.internal`, Passwort `SAMBA_ADMIN_PASSWORD`, Zertifikat akzeptieren.

## Workflows ändern und exportieren

1. Workflow in n8n bearbeiten und speichern/veröffentlichen.
2. Exportieren (bereinigt, ohne Owner und Zeitstempel):

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/export-workflows.ps1
   ```

   ```bash
   ./scripts/export-workflows.sh
   ```

3. `git diff workflows/` prüfen und committen.

Der Import läuft nur beim ersten Start, damit Änderungen in der UI erhalten bleiben. Um die Workflows aus dem Repo erneut einzuspielen:

```powershell
$env:N8N_FORCE_REIMPORT="true"; docker compose up -d --force-recreate n8n-import; docker compose restart n8n
```

```bash
N8N_FORCE_REIMPORT=true docker compose up -d --force-recreate n8n-import && docker compose restart n8n
```

## Rollenmodell anpassen

[`config/role-mapping.json`](config/role-mapping.json) ist die einzige Quelle für Abteilungen, OUs und Gruppen. Danach:

```powershell
docker compose restart samba-dc
```

Die AD-API legt neue OUs und Gruppen beim Start an. n8n liest das Modell bei jeder Ausführung über `GET /roles` neu.

## Projektstruktur

```
docker-compose.yml          Gesamter Stack (13 Container)
.env.example                Vorlage; .env wird per scripts/init-env.* erzeugt
config/role-mapping.json    RBAC-Modell: Abteilung -> OU + Gruppen
samba/                      Image: Samba AD DC + AD-API (Python, ohne Abhängigkeiten)
bootstrap/                  Zammad-Init (Ruby), n8n-Import (Credentials + Workflows)
workflows/                  Exportierte n8n-Workflows (JSON)
samples/                    Beispiel-Payloads für Joiner/Mover/Leaver
scripts/                    init-env, test-jml, export-workflows (PowerShell + Bash)
docs/                       Architektur, Workflows, Security, AD-API
```

## Betrieb und Fehlersuche

| Problem | Lösung |
|---|---|
| `port is already allocated` | Port in `.env` ändern (`N8N_HOST_PORT`, `ZAMMAD_HOST_PORT`) |
| `n8n-import` mit Exit 1 | `docker compose logs n8n-import`. Danach `docker compose up -d` erneut ausführen |
| Webhook liefert `404` | Workflow nicht veröffentlicht: in n8n öffnen und auf *Publish* klicken, oder den Re-Import oben ausführen |
| Webhook liefert `500 Error in workflow` | In Zammad liegt ein Fehler-Ticket. Details stehen in n8n unter *Executions* |
| Samba startet nicht (xattr/ACL) | `samba-data` muss ein Named Volume bleiben (kein Bind-Mount auf NTFS) |
| Zammad zeigt den Setup-Assistenten | `docker compose logs zammad-bootstrap`, danach `docker compose up -d zammad-bootstrap` |

Komplett zurücksetzen (löscht **alle** Lab-Daten):

```powershell
docker compose down -v
```

## Hinweis

Das ist ein **Lab** und keine Produktionsumgebung: HTTP statt HTTPS, ein Domain Controller, Secrets in `.env`. Was für den Produktivbetrieb fehlt, steht in [docs/security.md](docs/security.md#vom-lab-zur-produktion).
