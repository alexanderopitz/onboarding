# Security: Identity-Lifecycle

Der Identity-Lifecycle ist ein Sicherheitsthema. Die meisten Probleme mit Identitäten entstehen nicht beim Anlegen, sondern durch das, was danach **nicht** passiert:

| Risiko | Beispiel | Gegenmaßnahme im Lab |
|---|---|---|
| **Verwaiste Konten** | Ausgetretene Person kann sich noch per VPN anmelden | Leaver sperrt automatisch, sofort oder zum Stichtag, und verifiziert das Ergebnis |
| **Privilege Creep** | Nach drei Abteilungswechseln hat jemand Zugriff auf Vertrieb, HR und Finanzen | Mover entzieht alle verwalteten Gruppen, die nicht zur neuen Rolle gehören |
| **Zu frühe Konten** | Konto ist zwei Wochen vor dem Eintritt aktiv und ungenutzt | Joiner legt das Konto deaktiviert an und aktiviert es am Starttag |
| **Doppelte Identitäten** | Webhook-Retry legt `max.mustermann2` an | Idempotenz über `employeeID` (`409`) |
| **Manuelle Fehler** | Falsche Gruppe, Checkliste vergessen | RBAC aus einer Quelle, Ticket mit Checkliste |
| **Fehlende Nachweise** | Prüfer fragt: „Wann wurde das Konto gesperrt?“ | Audit-Log (AD-API) + n8n-Executions + Ticket-Notiz, verknüpft per Correlation-ID |
| **Halbe Änderungen** | Konto angelegt, Gruppen fehlen | Error Workflow erzeugt ein Ticket mit hoher Priorität |

## Kontrollen

### Least Privilege der Automation
- n8n kennt **keine** AD-Zugangsdaten. Es hat nur einen API-Token, der auf wenige Operationen beschränkt ist.
- Die AD-API verändert nur Konten **unterhalb von `OU=Lab`**. `Administrator`, `krbtgt` und Service-Konten liefern `403`.
- **Hinzufügen** ist nur für Gruppen aus der Allowlist (`role-mapping.json`) erlaubt. Der Versuch, `Domain Admins` zu vergeben, endet mit `403`. Entfernen ist erlaubt, denn weniger Rechte sind nie ein Risiko.
- Ziel-OUs kommen ebenfalls nur aus der Allowlist.
- Zammad: Der Service-Agent `n8n-automation` hat nur die Rolle *Agent* und nur Zugriff auf die Gruppe *IT-Onboarding*. Sein Token ist auf `ticket.agent` beschränkt, Admin-Rechte hat er nicht.

### Eingaben
- Webhooks sind per Header-Token geschützt. Ein falscher Token ergibt `403`, ohne dass der Workflow startet.
- Validierung in n8n (fachlich) **und** in der AD-API (technisch, Regex pro Feld, Body-Limit 64 KB).
- `samba-tool` wird mit einer argv-Liste ohne Shell aufgerufen. Damit ist keine Command Injection möglich. LDIF-Werte werden base64-kodiert, damit keine LDIF-Injection über Zeilenumbrüche möglich ist.
- HTML im Ticket wird escaped, damit keine Stored-XSS-Lücke in Zammad entsteht.

### Secrets
- Alle Secrets werden zufällig erzeugt (`scripts/init-env.*`) und liegen nur in `.env`. Die Datei steht in `.gitignore`.
- n8n speichert Credentials verschlüsselt (`N8N_ENCRYPTION_KEY`). Die Klartext-Datei für den Import existiert nur in einem temporären Verzeichnis.
- Exportierte Workflows enthalten nur Credential-**Referenzen**, keine Werte. `export-workflows.*` entfernt zusätzlich Owner- und Projektdaten.
- Das Initialpasswort steht **nie** im Log oder in der Webhook-Antwort. Es steht nur in einer **internen** Ticket-Notiz, die nur Agenten sehen.

### Nachvollziehbarkeit
- Audit-Log `/var/log/jml/audit.log` (Volume `jml-audit`) im Format JSON Lines: Zeitpunkt, Aktion, Ziel, Akteur (Correlation-ID), Details. Passwörter werden nie geloggt.
- Jede Execution ist in n8n gespeichert, dazu kommt ein Ticket pro Vorgang mit Abschlussnotiz.

```json
{"ts":"2026-12-19T19:56:18+00:00","action":"user.groups","target":"zoe.weiss","actor":"n8n:JML - Leaver (Austritt):exec-15","result":"ok","added":[],"removed":["GG_Alle_Mitarbeiter","GG_CRM_Benutzer","GG_VPN_Benutzer","GG_Vertrieb"]}
```

### Netzwerk
- Die AD-API ist nicht auf dem Host veröffentlicht, sondern nur im Docker-Netz `jml`.
- Datenbanken liegen in getrennten Netzen. Veröffentlichte Ports sind nur an `127.0.0.1` gebunden.

## Lessons Learned

**`samba-tool user setpassword` aktiviert deaktivierte Konten wieder.**
Beim ersten Testlauf war ein ausgetretenes Konto nach dem Leaver wieder **aktiv** (`userAccountControl: 512`). Der Workflow hatte zuerst deaktiviert und danach das Passwort zurückgesetzt. Behoben auf drei Ebenen:

1. **AD-API:** Ein Passwort-Reset stellt den vorherigen Status (deaktiviert) wieder her.
2. **Workflow:** Das Passwort wird vor der Deaktivierung zurückgesetzt.
3. **Verifikation:** Der Leaver prüft am Ende den tatsächlichen Zustand und meldet Abweichungen als Fehler-Ticket.

Die Lehre daraus: Bei Sicherheitsprozessen reicht „API hat 200 geliefert“ nicht. Der Endzustand muss geprüft werden.

## Bekannte Grenzen (bewusst im Lab)

| Punkt | Im Lab | In Produktion |
|---|---|---|
| Transport | HTTP zwischen Containern, n8n/Zammad über `http://localhost` | TLS überall, Reverse Proxy, HSTS |
| Initialpasswort | interne Zammad-Notiz | Temporary Access Pass, Self-Service-Onboarding, kein Passwort in Tickets |
| Passwort im Prozess | `samba-tool` bekommt das Passwort als argv (im Container per `ps` sichtbar) | LDAPS-`unicodePwd`-Modify oder Kerberos kpasswd |
| Secrets | `.env` | Vault, Docker Secrets, Key Vault |
| HR-Quelle | Webhook mit statischem Token | HR-System als *Source of Truth*, mTLS oder HMAC-signierte Requests, Replay-Schutz |
| Freigaben | keine | Vier-Augen-Prinzip für privilegierte Rollen (n8n *Wait for approval*) |
| Löschung | Konten bleiben in `OU=Deaktiviert` | geplanter Job: löschen nach Aufbewahrungsfrist (DSGVO) |
| Rezertifizierung | – | regelmäßiges Access Review pro Vorgesetztem |
| Systeme | nur AD | Entra ID/M365, SaaS über SCIM, Fachanwendungen |
| Verfügbarkeit | ein DC, keine Backups | zwei oder mehr DCs, Backups, Monitoring |
| Leaver-Stichtag | n8n-*Wait* (Execution in der DB) | idempotenter Scheduler und Abgleich gegen die HR-Daten (Reconciliation) |

## Vom Lab zur Produktion

1. **Reconciliation:** Ein täglicher Workflow vergleicht HR-Daten mit dem AD und meldet Konten ohne aktiven Vertrag. Das ist das wichtigste Sicherheitsnetz, falls ein Webhook verloren geht.
2. **Signierte Webhooks** (HMAC über den Body plus Zeitstempel) statt statischem Token.
3. **Freigabe-Workflow** für Rollen mit erhöhten Rechten.
4. **Löschkonzept:** deaktivieren, nach X Tagen löschen, Postfach archivieren.
5. **Monitoring:** Alarm bei fehlgeschlagenen Executions und bei Leaver-Verifikationsfehlern.
6. **Threat Model** der Automation: Wer n8n kontrolliert, kontrolliert Identitäten. Deshalb n8n-Admin-Zugang mit MFA und SSO, Rollen in n8n, getrennte Instanzen.
