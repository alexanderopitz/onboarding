# JML-Lab: Onboarding-Automation mit n8n, Samba AD und Zammad

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![n8n](https://img.shields.io/badge/n8n-3.7-EA4B71?logo=n8n&logoColor=white)
![Samba AD](https://img.shields.io/badge/Samba-AD%20DC-4A7DB5)
![Zammad](https://img.shields.io/badge/Zammad-7.3-F37D2A)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

🇬🇧 [English version](README.md) · Die ausführliche Dokumentation in [`docs/`](docs) ist auf Englisch.

Ein komplettes, lokal lauffähiges Lab für den **Identity-Lifecycle (Joiner – Mover – Leaver)**:

- **n8n** orchestriert die Prozesse (Workflows als JSON im Repo)
- **Samba AD** ersetzt ein echtes Active Directory (Konten, OUs, Gruppen)
- **Zammad** bekommt für jeden Vorgang ein Ticket mit Checkliste
- eine schlanke **AD-API** vor Samba sorgt dafür, dass n8n **keine Domain-Admin-Rechte** braucht

```
HR-System (curl/Skript) ──► n8n-Webhook ──► AD-API ──► Samba AD
                                │
                                └──────────► Zammad (Tickets)
```

| Vorgang | Was passiert automatisch |
|---|---|
| **Joiner** | Benutzername ableiten, Konto anlegen (idempotent), Gruppen nach Abteilung, Onboarding-Ticket + interne Passwort-Notiz, Konto bleibt bis zum Starttag deaktiviert |
| **Mover** | OU-Wechsel, Attribute, **alte Rechte entziehen**, neue vergeben, Ticket mit Rechte-Diff |
| **Leaver** | Ticket, sofort oder am letzten Tag 18:00: Passwort zufällig setzen, Konto sperren, alle Gruppen entfernen, nach `OU=Disabled`, Ergebnis prüfen |
| **Fehler** | Jeder Fehler erzeugt ein Ticket mit hoher Priorität |

## Screenshots

Die Screenshots zeigen die englische Oberfläche des Labs.

**Joiner in n8n:** Validierung, Konto anlegen, Gruppen nach Rolle, Zammad-Ticket. Zweige, die nicht gebraucht wurden (400, 409, Warten auf den Starttag), bleiben grau.

![Joiner-Workflow in n8n nach einem erfolgreichen Durchlauf](docs/images/n8n-joiner.webp)

**Leaver in n8n:** Zufallspasswort, Konto sperren, alle Gruppen entfernen, verschieben. Danach prüft *Verify lock* den Endzustand.

![Leaver-Workflow in n8n nach einem erfolgreichen Durchlauf](docs/images/n8n-leaver.webp)

| Zammad: Onboarding-Ticket mit Checkliste | Samba AD: Konto nach dem Leaver |
|---|---|
| ![Onboarding-Ticket in Zammad, Initialpasswort geschwärzt](docs/images/zammad-onboarding-ticket.png) | ![Gesperrtes Konto in OU=Disabled ohne Gruppenmitgliedschaften](docs/images/ad-leaver-result.png) |

Das Initialpasswort steht in einer internen Notiz, die nur Agenten sehen (im Screenshot geschwärzt). Das ist eine Abkürzung fürs Lab: In Produktion gehören Passwörter nicht in Tickets. Das Initialpasswort sollte stattdessen in einem **Passwortmanager** liegen, etwa als Einmal-Freigabe oder als Tresor-Eintrag für die neue Person, und im Ticket steht nur ein Verweis darauf. Mehr dazu in [docs/security.md](docs/security.md#known-limitations-deliberate-in-the-lab).

Nach dem Leaver ist das Konto gesperrt (`userAccountControl: 514`), liegt in `OU=Disabled`, verweist auf das Offboarding-Ticket und hat keine `memberOf`-Einträge mehr.

## Voraussetzungen

- Docker Desktop (Windows/macOS) oder Docker Engine + Compose v2 (Linux)
- ca. **6 GB freier RAM** und ca. 5 GB Speicherplatz
- frei auf 127.0.0.1: Port `5678` (n8n), `8080` (Zammad), `636` (LDAPS). Die Host-Ports lassen sich in der `.env` ändern.

## Schnellstart

**1. Secrets erzeugen** (legt `.env` mit Zufallswerten an):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init-env.ps1
```

```bash
./scripts/init-env.sh        # Linux/macOS
```

**2. Lab starten** (der erste Start dauert 2–6 Minuten):

```powershell
docker compose up -d --build
```

Samba-Domäne, OUs, Gruppen, Zammad (Admin, Gruppe `IT-Onboarding`, API-Token) und die n8n-Workflows werden dabei automatisch eingerichtet. Status prüfen:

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
./scripts/test-jml.sh
```

Erwartet: `201 created` → `200 moved` → `202 processing`. Danach liegen in Zammad drei Tickets in der Gruppe *IT-Onboarding*.

> Ein zweiter Joiner-Aufruf liefert `409 exists`. Das ist gewollt, weil es die Personalnummer schon gibt. Für ein weiteres Konto änderst du `employeeId` und den Namen in `samples/joiner.json`.

## Webhooks

Alle Webhooks erwarten eine **POST**-Anfrage mit dem Header `X-JML-Token` (Wert `JML_WEBHOOK_TOKEN` aus `.env`). Im Browser aufgerufen gibt es 404, weil der Browser GET sendet.

| Endpoint | Pflichtfelder | Optional |
|---|---|---|
| `POST /webhook/jml/joiner` | `employeeId`, `firstName`, `lastName`, `department`, `startDate` (YYYY-MM-DD), `managerEmail` | `jobTitle` |
| `POST /webhook/jml/mover` | `username`, `newDepartment`, `managerEmail` | `newJobTitle`, `effectiveDate` |
| `POST /webhook/jml/leaver` | `username`, `lastDay`, `managerEmail` | `immediate` (bool), `reason` |

Gültige Abteilungen: `IT`, `Sales`, `Finance`, `HR`. Für deutsche Bezeichnungen benennst du sie in [`config/role-mapping.json`](config/role-mapping.json) um und startest danach `docker compose restart samba-dc`.

## Ergebnis im AD prüfen

```powershell
docker compose exec samba-dc samba-tool user show juergen.mueller-lued
docker compose exec samba-dc tail -n 20 /var/log/jml/audit.log
```

Grafisch geht es mit einem LDAP-Browser wie Apache Directory Studio: `ldaps://localhost:636`, Benutzer `Administrator@lab.internal`, Passwort `SAMBA_ADMIN_PASSWORD`, Base-DN `DC=lab,DC=internal`.

## Workflows ändern und exportieren

Workflow in n8n bearbeiten und veröffentlichen, danach exportieren:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/export-workflows.ps1
```

Danach mit `git diff workflows/` prüfen und committen.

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
docs/                       Architektur, Workflows, Security, AD-API (Englisch)
```

## Fehlersuche

| Problem | Lösung |
|---|---|
| `port is already allocated` | Port in `.env` ändern (`N8N_HOST_PORT`, `ZAMMAD_HOST_PORT`) |
| PowerShell: „Ausführung von Skripts ist deaktiviert“ | `powershell -ExecutionPolicy Bypass -File …` verwenden |
| Webhook liefert `404` | GET statt POST gesendet, oder Workflow nicht veröffentlicht |
| Webhook liefert `500` | In Zammad liegt ein Fehler-Ticket, Details in n8n unter *Executions* |

Komplett zurücksetzen (löscht **alle** Lab-Daten):

```powershell
docker compose down -v
```

## Mehr

- [Architecture](docs/architecture.md): Container, Netze, warum eine AD-API
- [Workflows](docs/workflows.md): jeder Ablauf im Detail
- [Security](docs/security.md): Risiken im Identity-Lifecycle, Kontrollen, Lessons Learned, Weg in die Produktion
- [AD API](docs/ad-api.md): API-Referenz

## Key takeaways

- **Automation braucht Leitplanken, nicht nur Zugangsdaten.** n8n bekommt nie Schreibrechte im AD. Eine kleine API erzwingt die verwaltete OU, eine Gruppen-Allowlist und ein Audit-Log. Selbst eine kompromittierte Workflow-Engine kann so keine `Domain Admins` vergeben.
- **„HTTP 200“ ist kein Beweis.** `samba-tool setpassword` hat ein gesperrtes Leaver-Konto stillschweigend wieder aktiviert. Der Leaver prüft deshalb jetzt den tatsächlichen Endzustand und meldet Abweichungen als Ticket ([Details](docs/security.md#lessons-learned)).
- **Mover sind das vergessene Risiko.** Erst wenn bei jedem Abteilungswechsel die alten Rechte entzogen werden, sammeln sich keine Rechte an (Privilege Creep).
- **Idempotenz ist wichtig.** Webhooks werden wiederholt. Weil die Personalnummer der Schlüssel ist, kann kein Konto doppelt entstehen.
- **Infrastructure as Code lohnt sich.** Ein Befehl baut Domäne, Helpdesk und Workflows von Grund auf. So ließ sich jede Änderung auf einem sauberen System testen.

## Hinweis

Das ist ein **Lab**, keine Produktionsumgebung: HTTP statt HTTPS, ein einzelner Domain Controller, Secrets in `.env`. Was für den Produktivbetrieb fehlt, steht in [docs/security.md](docs/security.md#from-lab-to-production). Siehe auch [SECURITY.md](SECURITY.md).

## Lizenz

[MIT](LICENSE)
