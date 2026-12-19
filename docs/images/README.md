# Screenshots

Images referenced by the main README. When you replace one, keep the file name (PNG or WebP) so [`README.md`](../../README.md) keeps working.

| File | What to capture |
|---|---|
| `n8n-joiner.webp` | n8n editor with the **JML - Joiner** workflow, the whole canvas visible (press `1` / "zoom to fit") |
| `n8n-leaver.webp` | n8n editor with the **JML - Leaver** workflow |
| `zammad-onboarding-ticket.png` | Zammad ticket "Onboarding: …" showing the **first (public) article** with the checklist |
| `ad-leaver-result.png` | Terminal output of `samba-tool user show juergen.mueller-lued --attributes=distinguishedName,userAccountControl,description,memberOf` after the leaver |

## Before you take a screenshot

Screenshots are published together with the repository. Check every image for:

- **Initial passwords.** The onboarding ticket contains an internal note *"Initial password (internal)"* with a real password. Black out the password (as in the current image), crop the article, or take the screenshot before scrolling down to it.
- **Tokens and credentials.** Never open the credential dialogs in n8n (*JML AD API*, *JML Zammad API*, *JML Webhook*) while capturing, and never show your `.env`.
- **Personal data.** Use the sample people from `samples/` only. Do not show your own name or email (e.g. the n8n user menu in the bottom left, or your Zammad avatar).
- **Browser chrome.** Crop away bookmarks, other tabs and the address bar if they show anything private.

Tip: Windows `Win + Shift + S`, macOS `Cmd + Shift + 4`. Keep images below ~500 KB (for example 1600 px wide).
