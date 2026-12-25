# JML-Lab: Onboarding-Automation mit n8n, Samba AD und Zammad

[![CI](https://github.com/alexanderopitz/onboarding/actions/workflows/ci.yml/badge.svg)](https://github.com/alexanderopitz/onboarding/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![n8n](https://img.shields.io/badge/n8n-3.7-EA4B71?logo=n8n&logoColor=white)
![Samba AD](https://img.shields.io/badge/Samba-AD%20DC-4A7DB5)
![Zammad](https://img.shields.io/badge/Zammad-7.3-F37D2A)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

🇬🇧 [English version](README.md) · Die ausführliche Dokumentation in [`docs/`](docs) ist auf Englisch.

Ein komplettes, lokal lauffähiges Lab für den **Identity-Lifecycle (Joiner – Mover – Leaver)**, mit Sicherheitskontrollen wie in Produktion:

- **n8n** orchestriert die Prozesse (Workflows als JSON im Repo)
- **Samba AD** ersetzt ein echtes Active Directory (Konten, OUs, Gruppen)
- **Zammad** bekommt für jeden Vorgang ein Ticket mit Checkliste
- eine schlanke **AD-API** vor Samba sorgt dafür, dass n8n **keine Domain-Admin-Rechte** braucht
- ein **Webhook-Gateway** prüft HMAC-Signatur, Zeitstempel, Replays und Rate-Limit über TLS
- **Password Pusher** übergibt Initialpasswörter als Einmal-Link
- **Loki + Grafana** erkennen Identitätsänderungen am Workflow vorbei

![End-to-End-Testlauf: 36 Checks von Webhook-Security bis Detection](docs/images/e2e-demo.svg)

```
HR-System ──HTTPS + HMAC──► Webhook-Gateway ──► n8n ──► AD-API ──► Samba AD ──Audit──► Loki/Grafana
                                                 │         └──► Password Pusher (Einmal-Link)    │
                                                 └──► Zammad (Tickets, Freigaben) ◄─── Alarme ───┘
```

| Vorgang | Was passiert automatisch |
|---|---|
| **Joiner** | Benutzername ableiten (Umlaute, Kollisionen, 20-Zeichen-Grenze), Konto anlegen (idempotent), Gruppen nach Abteilung, Onboarding-Ticket + **Einmal-Link fürs Passwort**, Konto bleibt bis zum Starttag deaktiviert |
| **Mover** | OU-Wechsel, Attribute, **alte Rechte entziehen**, neue vergeben, Ticket mit Rechte-Diff. **Privilegierte Gruppen** warten auf eine **Vier-Augen-Freigabe** in Zammad |
| **Leaver** | Ticket, sofort oder am letzten Tag 18:00: Passwort zufällig setzen, Konto sperren, alle Gruppen entfernen, nach `OU=Disabled`, Ergebnis prüfen |
| **Freigabe** | Freigebende Person setzt das Ticket auf *approved*: n8n prüft Freigabeliste und Freigebende ≠ Antragsteller, dann wird die Gruppe vergeben |
| **Detection** | Gruppen- oder Kontoänderung **außerhalb** des Workflows (z. B. direkt per LDAP) → Grafana-Alarm → Security-Ticket |
| **Fehler** | Jeder Fehler erzeugt ein Ticket mit hoher Priorität |

## Screenshots

Die Screenshots zeigen die englische Oberfläche des Labs.

**Joiner in n8n:** Validierung, Benutzername von der AD-API, Konto anlegen, Gruppen nach Rolle, Zammad-Ticket mit dem Einmal-Link fürs Passwort. Zweige, die nicht gebraucht wurden (400, 409, Warten auf den Starttag), bleiben grau.

![Joiner-Workflow in n8n nach einem erfolgreichen Durchlauf](docs/images/n8n-joiner.png)

**Leaver in n8n:** Zufallspasswort, Konto sperren, alle Gruppen entfernen, verschieben. Danach prüft *Verify lock* den Endzustand.

![Leaver-Workflow in n8n nach einem erfolgreichen Durchlauf](docs/images/n8n-leaver.png)

| Zammad: Onboarding-Ticket mit Einmal-Link fürs Passwort | Samba AD: Konto nach dem Leaver |
|---|---|
| ![Onboarding-Ticket in Zammad: Gruppen, Checkliste und eine interne Notiz, die nur einen Einmal-Link fürs Passwort enthält](docs/images/zammad-onboarding-ticket.png) | ![Gesperrtes Konto in OU=Disabled ohne Gruppenmitgliedschaften](docs/images/ad-leaver-result.png) |

Die interne Notiz enthält nur einen **Einmal-Link** von Password Pusher (Token im Screenshot geschwärzt): Er funktioniert für einen Aufruf und läuft nach 3 Tagen ab.

| Einmal-Link, erster Aufruf (Passwort geschwärzt) | Derselbe Link ein zweites Mal |
|---|---|
| ![Password-Pusher-Seite: verschwommenes Passwort, "0 more views (this is the last view)"](docs/images/pwpush-one-time-view.png) | ![Password-Pusher-Seite: "this secret link has expired"](docs/images/pwpush-expired.png) |

 Das Passwort selbst erreicht weder n8n noch Zammad. Details in [docs/password-handover.md](docs/password-handover.md), dort auch der passwortlose Weg mit einem Entra Temporary Access Pass. Nach dem Leaver ist das Konto gesperrt (`userAccountControl: 514`), liegt in `OU=Disabled`, verweist auf das Offboarding-Ticket und hat keine `memberOf`-Einträge mehr.

**Vier-Augen-Freigabe:** Die Stellenbezeichnung *System Administrator* würde `GG_Server_Admins` vergeben. Der Mover vergibt die normalen Gruppen, entzieht die alten und stellt stattdessen einen Freigabe-Antrag. Sobald jemand von der Freigabeliste (und nicht die beantragende Person) ihn auf *approved* setzt, wird die Gruppe vergeben, und das Move-Ticket dokumentiert, wer freigegeben hat.

| Freigabe-Antrag in IT-Approvals | Move-Ticket nach der Freigabe |
|---|---|
| ![Freigabe-Ticket in Zammad: Benutzer, beantragte Gruppe, Antragsteller, Move-Ticket](docs/images/zammad-approval-request.png) | ![Move-Ticket: hinzugefügte und entzogene Gruppen, Warten auf Freigabe, danach die Notiz, dass die privilegierte Gruppe nach Vier-Augen-Freigabe vergeben wurde](docs/images/zammad-move-approved.png) |

**Mover in n8n:** Verschieben, Attribute, Gruppen-Diff, Move-Ticket. Danach führt *Privileged groups requested?* zum Freigabe-Ticket.

![Mover-Workflow in n8n: Der privilegierte Zweig legt ein Freigabe-Ticket an](docs/images/n8n-mover.png)

**Freigabe in n8n:** Der Zammad-Trigger startet ihn. Er liest Ticket, Artikel und Verlauf, prüft das Vier-Augen-Prinzip und vergibt die Gruppe über die AD-API.

![Freigabe-Workflow in n8n nach einem genehmigten Antrag](docs/images/n8n-approval.png)

**Detection:** Ein Admin fügt direkt per LDAP, am Workflow vorbei, ein Gruppenmitglied hinzu und deaktiviert ein Konto. Grafana erkennt beides im Audit-Log von Samba, und n8n legt pro Alarm ein Ticket mit hoher Priorität an.

| Security-Ticket in IT-Security | Grafana: Änderungen durch den Workflow vs. am Workflow vorbei |
|---|---|
| ![Security-Ticket in Zammad mit Regel, Zeitpunkt und Triage-Checkliste](docs/images/zammad-security-alert.png) | ![Grafana-Dashboard: links Änderungen über die AD-API, rechts Änderungen am Workflow vorbei mit SID und Quelladresse](docs/images/grafana-detection.png) |

## Voraussetzungen

- Docker Desktop (Windows/macOS) oder Docker Engine + Compose v2 (Linux)
- RAM und Speicher hängen vom Profil ab (`COMPOSE_PROFILES` in `.env`):

| Profil | Was läuft | Freier RAM |
|---|---|---|
| `full` (Standard) | alles inkl. Zammad (16 Container) | ~3 GB |
| `full,siem` | zusätzlich Loki, Alloy, Grafana (19 Container) | ~3,3 GB |
| `lite` | schlanker Zammad-Ersatz statt Zammad (8 Container); Tickets unter `http://localhost:8080`, keine Freigaben | ~1,2 GB |
| `lite,siem` | lite plus Detection | ~1,5 GB |

- frei auf 127.0.0.1: `8443` (Webhook-Gateway), `5678` (n8n), `8080` (Zammad), `5100` (Password Pusher), `3000` (Grafana, `siem`), `636` (LDAPS). Die Host-Ports lassen sich in der `.env` ändern.

## Schnellstart

**1. Secrets erzeugen** (legt `.env` mit Zufallswerten an):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init-env.ps1
```

```bash
./scripts/init-env.sh        # Linux/macOS
```

**2. Profil wählen** (optional): Standard in `.env` ist `COMPOSE_PROFILES=full`. Auf Rechnern mit wenig RAM `lite`, für Detection zusätzlich `,siem`.

**3. Lab starten** (der erste Start dauert 2–6 Minuten):

```powershell
docker compose up -d --build
```

Samba-Domäne, OUs, Gruppen, Zammad (Admin, Gruppen `IT-Onboarding`, `IT-Approvals`, `IT-Security`, API-Token, Freigabe-Trigger), Password Pusher, das TLS-Zertifikat des Gateways und die n8n-Workflows werden dabei automatisch eingerichtet. Status prüfen:

```powershell
docker compose ps -a
```

**4. Oberflächen öffnen**

| Dienst | URL | Login |
|---|---|---|
| n8n | http://localhost:5678 | Beim ersten Aufruf Owner-Konto anlegen |
| Zammad | http://localhost:8080 | `ZAMMAD_ADMIN_EMAIL` / `ZAMMAD_ADMIN_PASSWORD` aus `.env` |
| Grafana (`siem`) | http://localhost:3000 | `admin` / `GRAFANA_ADMIN_PASSWORD` aus `.env` |
| Password Pusher | http://localhost:5100 | kein Login; öffnet nur Einmal-Links |

**5. JML-Durchlauf testen**

```powershell
powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1
```

```bash
./scripts/test-jml.sh
```

Erwartet: `201 created` → `200 moved` → `202 processing`. Danach liegen in Zammad drei Tickets in der Gruppe *IT-Onboarding*.

**6. Kompletten End-to-End-Test laufen lassen** (derselbe wie in der CI, 36 Checks; unter Windows in Git Bash):

```bash
./scripts/e2e-test.sh
```

> Ein zweiter Joiner-Aufruf liefert `409 exists`. Das ist gewollt, weil es die Personalnummer schon gibt. Für ein weiteres Konto änderst du `employeeId` und den Namen in `samples/joiner.json`.

## Webhooks

Das HR-System schickt **signierte** POST-Anfragen an das Gateway `https://localhost:8443`:

- `X-JML-Timestamp`: Unix-Zeit in Sekunden (höchstens 5 Minuten Abweichung)
- `X-JML-Signature`: `v1=` + HMAC-SHA256 (hex) mit `JML_HMAC_SECRET` über `<timestamp>.<pfad>.<roher body>`

```bash
ts=$(date +%s); path=/webhook/jml/joiner
sig=$({ printf '%s.%s.' "$ts" "$path"; cat samples/joiner.json; } | openssl dgst -sha256 -hmac "$JML_HMAC_SECRET" | sed 's/^.*= //')
curl --cacert certs/webhook-gateway.crt -H 'Content-Type: application/json' \
  -H "X-JML-Timestamp: $ts" -H "X-JML-Signature: v1=$sig" \
  --data-binary @samples/joiner.json "https://localhost:8443$path"
```

`scripts/test-jml.*` machen genau das und legen das Lab-Zertifikat unter `certs/` ab (gepinnt, nicht ignoriert). Unsignierte, alte, veränderte oder wiederholte Anfragen erreichen n8n nicht ([Details](docs/security.md#webhook-gateway-hr-system---n8n)).

| Endpoint | Pflichtfelder | Optional |
|---|---|---|
| `POST /webhook/jml/joiner` | `employeeId`, `firstName`, `lastName`, `department`, `startDate` (YYYY-MM-DD), `managerEmail` | `jobTitle` |
| `POST /webhook/jml/mover` | `username`, `newDepartment`, `managerEmail` | `newJobTitle`, `effectiveDate` |
| `POST /webhook/jml/leaver` | `username`, `lastDay`, `managerEmail` | `immediate` (bool), `reason` |

Gültige Abteilungen: `IT`, `Sales`, `Finance`, `HR`. Die Stellenbezeichnung *System Administrator* führt zur privilegierten Gruppe `GG_Server_Admins` und damit zur [Vier-Augen-Freigabe](docs/approval.md) (`samples/mover-privileged.json`). Für deutsche Bezeichnungen benennst du sie in [`config/role-mapping.json`](config/role-mapping.json) um und startest danach `docker compose restart samba-dc`.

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

[`config/role-mapping.json`](config/role-mapping.json) ist die einzige Quelle für Abteilungen, OUs, Gruppen, privilegierte Gruppen und Freigebende. Danach:

```powershell
docker compose restart samba-dc
```

Die AD-API legt neue OUs und Gruppen beim Start an. n8n liest das Modell bei jeder Ausführung über `GET /roles` neu.

## Projektstruktur

```
docker-compose.yml          Gesamter Stack mit den Profilen full / lite / siem
.env.example                Vorlage; .env wird per scripts/init-env.* erzeugt
config/role-mapping.json    RBAC-Modell: Abteilung -> OU + Gruppen, privilegierte Gruppen, Freigebende
samba/                      Image: Samba AD DC + AD-API (Python, ohne Abhängigkeiten)
proxy/                      Image: Webhook-Gateway (nginx + njs: TLS, HMAC, Replay, Rate-Limit)
lite/                       Image: Zammad-Ersatz für das lite-Profil
monitoring/                 Loki, Alloy, Grafana (Dashboard + Detection-Regeln)
bootstrap/                  Zammad-, Password-Pusher- und n8n-Bootstrap
workflows/                  Exportierte n8n-Workflows (JSON)
samples/                    Beispiel-Payloads für Joiner/Mover/Leaver
scripts/                    init-env, test-jml, e2e-test, wait-ready, export-workflows
tests/                      pytest: Benutzernamen, Sicherheitsregeln der AD-API, lite-Ersatz
.github/workflows/ci.yml    Lint, Unit-Tests, Trivy, End-to-End-Test des ganzen Stacks
docs/                       Architektur, Workflows, Security, Freigabe, Detection, Passwortübergabe, AD-API (Englisch)
```

## Continuous Integration

Jeder Push startet [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

| Job | Was passiert |
|---|---|
| Lint | ruff (inkl. Bandit-Regeln), hadolint, shellcheck, gitleaks über die ganze Historie, JSON/Compose/njs-Syntax |
| Unit-Tests | pytest: Benutzernamen (Umlaute, Doppelnamen, Kollisionen, 20 Zeichen), Sicherheitsregeln der AD-API (Allowlist, verwaltete OU, Vier-Augen, der Leaver-Reaktivierungs-Bug, keine Passwörter im Audit-Log) |
| Image-Scan | Trivy auf die drei eigenen Images (Ergebnisse im Security-Tab, bricht bei behebbaren CRITICAL ab) und auf die Konfiguration |
| End-to-End | Startet den **kompletten** Stack auf dem Runner (`full,siem` mit 19 Containern sowie `lite`), führt `scripts/e2e-test.sh` aus, lädt alle Logs als Artefakt hoch (Secrets maskiert) |

## Fehlersuche

| Problem | Lösung |
|---|---|
| `port is already allocated` | Port in `.env` ändern (`WEBHOOK_HOST_PORT`, `N8N_HOST_PORT`, `ZAMMAD_HOST_PORT`, `PWPUSH_HOST_PORT`, `GRAFANA_HOST_PORT`) |
| Webhook liefert `401` | Signatur falsch: `JML_HMAC_SECRET` und Uhrzeit (±5 Min.) prüfen, genau die gesendeten Bytes inkl. Pfad signieren |
| Webhook liefert `409` mit `"rejected"` | Dieselbe signierte Anfrage kam zweimal (Replay-Schutz). Neu signieren |
| Freigabe passiert nicht | Nur im Profil `full`. Freigebende Person muss in `approvers` stehen und darf nicht Antragsteller sein (siehe Fehler-Ticket) |
| Update von einem älteren Stand | Die neuen `CHANGE_ME`-Schlüssel aus `.env.example` in die eigene `.env` übernehmen |
| PowerShell: „Ausführung von Skripts ist deaktiviert“ | `powershell -ExecutionPolicy Bypass -File …` verwenden |
| Webhook liefert `404`/`405` | GET statt POST gesendet, Port 5678 statt Gateway genutzt, oder Workflow nicht veröffentlicht |
| Webhook liefert `500` | In Zammad liegt ein Fehler-Ticket, Details in n8n unter *Executions* |

Komplett zurücksetzen (löscht **alle** Lab-Daten):

```powershell
docker compose down -v
```

## Mehr

- [Architecture](docs/architecture.md): Container, Netze, warum eine AD-API
- [Workflows](docs/workflows.md): jeder Ablauf im Detail
- [Security](docs/security.md): Risiken im Identity-Lifecycle, Kontrollen, Lessons Learned, Weg in die Produktion
- [Approval](docs/approval.md): Vier-Augen-Prinzip für privilegierte Gruppen
- [Detection](docs/detection.md): Alarm bei Änderungen am Workflow vorbei (Loki, Grafana, MITRE ATT&CK)
- [Password handover](docs/password-handover.md): Einmal-Link und Entra Temporary Access Pass
- [AD API](docs/ad-api.md): API-Referenz

## Key takeaways

- **Automation braucht Leitplanken, nicht nur Zugangsdaten.** n8n bekommt nie Schreibrechte im AD. Eine kleine API erzwingt die verwaltete OU, eine Gruppen-Allowlist, das Vier-Augen-Prinzip für privilegierte Gruppen und ein Audit-Log. Selbst eine kompromittierte Workflow-Engine kann so keine `Domain Admins` vergeben.
- **„HTTP 200“ ist kein Beweis.** `samba-tool setpassword` hat ein gesperrtes Leaver-Konto stillschweigend wieder aktiviert. Der Leaver prüft deshalb jetzt den tatsächlichen Endzustand und meldet Abweichungen als Ticket ([Details](docs/security.md#lessons-learned)).
- **Die Automation muss der einzige Weg sein.** Die AD-API schreibt lokal, also ist jede Änderung im Netzwerk-Audit-Log von Samba am Prozess vorbei gelaufen. Diese eine Invariante ergibt eine Detection-Regel ohne Fehlalarme.
- **Secrets sollten nicht reisen.** Das Initialpasswort geht von der AD-API direkt in einen Einmal-Link. n8n, Zammad und die Logs sehen es nie.
- **Mover sind das vergessene Risiko.** Erst wenn bei jedem Abteilungswechsel die alten Rechte entzogen werden, sammeln sich keine Rechte an (Privilege Creep).
- **Idempotenz ist wichtig.** Webhooks werden wiederholt. Weil die Personalnummer der Schlüssel ist, kann kein Konto doppelt entstehen.
- **Infrastructure as Code lohnt sich.** Ein Befehl baut Domäne, Helpdesk und Workflows von Grund auf. Die CI macht genau das bei jedem Push und prüft danach 36 End-to-End-Checks.

## Hinweis

Das ist ein **Lab**, keine Produktionsumgebung: selbstsigniertes TLS nur am Gateway, ein einzelner Domain Controller, Secrets in `.env`. Was für den Produktivbetrieb fehlt, steht in [docs/security.md](docs/security.md#from-lab-to-production). Siehe auch [SECURITY.md](SECURITY.md).

## Entstehung

Der Großteil des Codes und der Workflows ist mit Hilfe von KI-Assistenten entstanden. Von mir stammen die Anforderungen und Architekturentscheidungen. Außerdem habe ich das Ergebnis getestet und Teile des Codes geprüft.

- **Automatische Tests:** Unit-Tests, Image-Scans und ein End-to-End-Test des laufenden Labs
- **Von Hand getestet:** im Lab auf meinem eigenen PC
- **Nicht getestet:** produktiver Einsatz

## Lizenz

[MIT](LICENSE)
