# Workflows

Alle Workflows liegen als exportiertes n8n-JSON in [`workflows/`](../workflows) und werden beim ersten Start automatisch importiert.

| Datei | Workflow | ID | Trigger |
|---|---|---|---|
| `00-jml-fehlerbehandlung.json` | JML - Fehlerbehandlung | `jmlErrorHandler1` | Error Trigger |
| `01-jml-joiner.json` | JML - Joiner (Eintritt) | `jmlJoinerFlow001` | `POST /webhook/jml/joiner` |
| `02-jml-mover.json` | JML - Mover (Wechsel) | `jmlMoverFlow0001` | `POST /webhook/jml/mover` |
| `03-jml-leaver.json` | JML - Leaver (Austritt) | `jmlLeaverFlow001` | `POST /webhook/jml/leaver` |

**Gemeinsame Prinzipien**

- **Authentifizierung:** Webhooks verlangen den Header `X-JML-Token` (Credential *JML Webhook (HR-System)*). Bei falschem Token antwortet n8n mit `403`.
- **Validierung zuerst:** Ungültige Eingaben werden mit `400` und einer Fehlerliste abgelehnt, bevor sich etwas im AD ändert.
- **Rollenmodell zur Laufzeit:** Jeder Workflow lädt `GET /roles` von der AD-API. Gruppen und OUs stehen also nicht fest im Workflow.
- **Korrelation:** Jeder AD-Aufruf sendet `X-Correlation-Id: n8n:<Workflow>:exec-<ID>`. Damit lässt sich jeder Eintrag im Audit-Log einer n8n-Execution zuordnen.
- **Fehler:** Alle Workflows haben `JML - Fehlerbehandlung` als *Error Workflow* eingetragen.

**Credentials** (werden aus `.env` erzeugt, Typ *Header Auth*)

| Name | ID | Header |
|---|---|---|
| JML AD-API | `jmlAdApiCred0001` | `Authorization: Bearer <AD_API_TOKEN>` |
| JML Zammad API | `jmlZammadCred001` | `Authorization: Token token=<ZAMMAD_API_TOKEN>` |
| JML Webhook (HR-System) | `jmlWebhookCred01` | `X-JML-Token: <JML_WEBHOOK_TOKEN>` |

---

## 1. Joiner (Eintritt)

```mermaid
flowchart LR
    A[Webhook Joiner] --> B[AD: Rollenmodell laden] --> C[Validieren & RBAC] --> D{gültig?}
    D -- nein --> R400[Antwort 400]
    D -- ja --> E[AD: Freien Benutzernamen ermitteln] --> F[AD: Konto anlegen] --> G[Ergebnis prüfen] --> H{neu?}
    H -- nein --> R409[Antwort 409]
    H -- ja --> I[AD: Gruppen zuweisen] --> J[Ticket-Inhalt erstellen] --> K[Zammad: Onboarding-Ticket]
    K --> L[Zammad: Interne Notiz Passwort] --> R201[Antwort 201] --> M{Start in Zukunft?}
    M -- ja --> N[Warten bis Starttag 07:00] --> O[AD: Konto aktivieren] --> P[Zammad: Notiz]
```

**Eingabe**

```json
{
  "employeeId": "P-10042",
  "firstName": "Jürgen",
  "lastName": "Müller-Lüdenscheidt",
  "department": "Vertrieb",
  "jobTitle": "Account Manager",
  "startDate": "2026-01-05",
  "managerEmail": "chefin.vertrieb@lab.internal"
}
```

**Logik**

1. **Benutzername:** `vorname.nachname` in Kleinbuchstaben. Umlaute werden umgeschrieben (ä→ae, ß→ss), andere Akzente entfernt, maximal 20 Zeichen (`sAMAccountName`). Ist der Name vergeben, liefert die AD-API `name2`, `name3` usw.
2. **Birthright-Gruppen:** `baselineGroups` + Gruppen der Abteilung + Gruppen, deren Schlüssel im Jobtitel vorkommt (z. B. „Teamleitung“).
3. **Konto:** wird in der OU der Abteilung angelegt, mit zufälligem 20-stelligem Initialpasswort und *Passwort bei nächster Anmeldung ändern*.
4. **Idempotenz:** Gibt es die `employeeId` schon, antwortet der Workflow mit `409` und ändert nichts. Wiederholte Webhooks erzeugen also keine Doppelkonten.
5. **Starttermin in der Zukunft:** Das Konto wird **deaktiviert** angelegt. Ein *Wait*-Node wartet bis zum Starttag 07:00 und aktiviert es dann. Die Execution bleibt so lange in der n8n-DB gespeichert.

**Antworten**

| Code | Body |
|---|---|
| `201` | `{status:"created", username, mail, enabled, activateAt, groups, ticket:{id, number}}` (ohne Passwort) |
| `400` | `{status:"rejected", errors:[...]}` |
| `409` | `{status:"exists", username}` |
| `500` | Fehler im Ablauf, dazu ein Fehler-Ticket in Zammad |

---

## 2. Mover (Wechsel)

```mermaid
flowchart LR
    A[Webhook Mover] --> B[Rollenmodell] --> C[AD: Benutzer lesen] --> D[Validieren & Rechte-Diff] --> E{gültig?}
    E -- nein --> RE[Antwort 400/403/404]
    E -- ja --> F[AD: In neue OU verschieben] --> G[AD: Attribute aktualisieren] --> H[AD: Gruppen anpassen] --> I[Ticket-Inhalt] --> J[Zammad: Wechsel-Ticket] --> R[Antwort 200]
```

**Eingabe**

```json
{
  "username": "juergen.mueller-lued",
  "newDepartment": "IT",
  "newJobTitle": "Teamleitung Service Desk",
  "effectiveDate": "2027-01-01",
  "managerEmail": "leitung.it@lab.internal"
}
```

**Rechte-Diff (Kern des Mover-Prozesses)**

```
Soll   = Birthright(neue Abteilung, neuer Titel)
Ist    = aktuelle Gruppen des Kontos
Add    = Soll − Ist
Remove = (Ist ∩ verwaltete Gruppen) − Soll     ← alte Rechte werden ENTZOGEN
Review = Ist − verwaltete Gruppen               ← manuell vergebene Gruppen: nur melden
```

So sammeln sich bei Abteilungswechseln keine Rechte an (*Privilege Creep*). Gruppen außerhalb des Rollenmodells entfernt der Workflow nicht selbst. Sie erscheinen im Ticket als Punkt für das Access Review.

Abgelehnt werden: unbekannter Benutzer (`404`), Konten außerhalb von `OU=Lab` (`403`, z. B. `Administrator`) und deaktivierte Konten.

**Antwort `200`:** `{status:"moved", username, ou, added, removed, unmanagedForReview, ticket}`

> `effectiveDate` wird im Ticket dokumentiert, der Wechsel läuft aber sofort. Für einen späteren Stichtag lässt sich wie beim Joiner ein *Wait*-Node einfügen.

---

## 3. Leaver (Austritt)

```mermaid
flowchart LR
    A[Webhook Leaver] --> B[Rollenmodell] --> C[AD: Benutzer lesen] --> D[Validieren & Zeitpunkt] --> E{gültig?}
    E -- nein --> RE[Antwort Fehler]
    E -- ja --> F[Ticket-Inhalt] --> G[Zammad: Offboarding-Ticket] --> R[Antwort 202] --> H{sofort?}
    H -- nein --> W[Warten bis letzter Tag 18:00] --> I
    H -- ja --> I[AD: Benutzer erneut lesen]
    I --> J[Passwort zufällig setzen] --> K[Konto deaktivieren] --> L[Alle Gruppen entfernen] --> M[Beschreibung setzen] --> N[Nach OU=Deaktiviert] --> V[Sperre verifizieren] --> Z[Zammad: Notiz]
```

**Eingabe**

```json
{
  "username": "juergen.mueller-lued",
  "lastDay": "2027-01-31",
  "reason": "Eigenkündigung",
  "immediate": true,
  "managerEmail": "leitung.it@lab.internal"
}
```

- `immediate: true` (fristlose Kündigung, Sicherheitsvorfall) oder `lastDay` heute bzw. in der Vergangenheit: Die Sperre läuft **sofort**, das Ticket bekommt Priorität *high*.
- Sonst wartet der Workflow bis `lastDay` 18:00 und liest den Benutzer **danach neu ein**, weil sich Gruppen in der Zwischenzeit geändert haben können.
- **Reihenfolge:** Das Passwort wird *vor* der Deaktivierung zurückgesetzt, weil `samba-tool setpassword` ein deaktiviertes Konto wieder aktiviert (siehe [Security → Lessons Learned](security.md#lessons-learned)).
- **Verifikation:** Der Node *Sperre verifizieren* prüft am Ende: Konto deaktiviert, keine Gruppen mehr, OU stimmt. Weicht etwas ab, bricht er mit einem Fehler ab und es entsteht ein Fehler-Ticket mit hoher Priorität.
- Das Konto wird **nicht gelöscht**. Es bleibt deaktiviert in `OU=Deaktiviert`, wegen der Aufbewahrungsfrist und der Nachvollziehbarkeit.

**Antwort `202`:** `{status:"processing"|"scheduled", username, effectiveAt, ticket}`

---

## 0. Fehlerbehandlung

Der Error Trigger erzeugt ein Zammad-Ticket mit Priorität *3 high* und dem Tag `fehler`. Es enthält Workflow, Execution-ID, den letzten Node und die Fehlermeldung. Der Hinweis darin: Die Identitätsänderung kann unvollständig sein, also etwa ein Konto ohne Gruppen.

> In n8n ab Version 3 muss auch der Error Workflow **veröffentlicht** sein, sonst wird er nicht aufgerufen. Das erledigt `n8n-import`.

Test: `docker compose stop samba-dc`, Joiner aufrufen, danach `docker compose start samba-dc`.
