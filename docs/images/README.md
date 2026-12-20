# Screenshots

Images referenced by the main README. When you replace one, keep the file name (PNG or WebP) so [`README.md`](../../README.md) keeps working.

| File | What to capture |
|---|---|
| `n8n-joiner.png` | n8n, dark theme, workflow **JML - Joiner** → *Executions* → last successful run, whole canvas visible (press `1` / "zoom to fit") |
| `n8n-mover.png` | Same for **JML - Mover**, a run with `samples/mover-privileged.json` (approval branch) |
| `n8n-leaver.png` | Same for **JML - Leaver** (`"immediate": true`) |
| `n8n-approval.png` | Same for **JML - Access Approval**, an approved request |
| `pwpush-one-time-view.png` | The page behind a one-time link. **Redact the password** (Password Pusher blurs it, but do not rely on that) |
| `pwpush-expired.png` | The same link opened a second time |
| `zammad-onboarding-ticket.png` | Zammad ticket "Onboarding: …" after `test-jml joiner`: checklist and the internal note with the one-time link (**redact the token** after `/p/`) |
| `zammad-approval-request.png` | Ticket "Approval required: …" in IT-Approvals after `test-jml mover samples/mover-privileged.json` |
| `zammad-move-approved.png` | The move ticket after the approval ticket was set to *approved* (shows the "granted" note) |
| `zammad-security-alert.png` | Ticket "Security alert: …" in IT-Security after an out-of-band change (see [docs/detection.md](../detection.md)) |
| `grafana-detection.png` | Grafana dashboard *JML identity audit* (kiosk mode: append `&kiosk` to the URL) |
| `e2e-demo.svg` | Generated, not captured: `./scripts/e2e-test.sh \| tee e2e.log`, then `python3 scripts/make-demo-svg.py e2e.log docs/images/e2e-demo.svg` |
| `ad-leaver-result.png` | Terminal output (no user name in the prompt path) of `samba-tool user show juergen.mueller-lued --attributes=distinguishedName,userAccountControl,description,memberOf` after the leaver |

## Before you take a screenshot

Screenshots are published together with the repository. Check every image for:

- **Password links.** The onboarding ticket contains a working one-time link to the initial password. Black out the token after `/p/` (as in the current image) or open the link first, so it is used up.
- **Tokens and credentials.** Never open the credential dialogs in n8n (*JML AD API*, *JML Zammad API*, *JML Webhook*, *JML Zammad webhook*, *JML Grafana alerts*) while capturing, and never show your `.env`.
- **Personal data.** Use the sample people from `samples/` only. Do not show your own name or email (e.g. the n8n user menu in the bottom left, or your Zammad avatar).
- **Browser chrome.** Crop away bookmarks, other tabs and the address bar if they show anything private.

Tip: Windows `Win + Shift + S`, macOS `Cmd + Shift + 4`. Keep images below ~500 KB (for example 1600 px wide).
