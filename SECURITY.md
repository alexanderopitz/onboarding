# Security policy

## Scope

This repository is a **lab** for learning and demonstrating identity lifecycle automation. It is not hardened for production use. Known limitations are listed in [docs/security.md](docs/security.md#known-limitations-deliberate-in-the-lab).

**Do not expose the lab to the internet.** By default all ports are bound to `127.0.0.1`. Keep it that way.

## Reporting a vulnerability

If you find a security issue in the code (for example a way to bypass the AD API allowlist or the managed-OU restriction), please open a [private security advisory](../../security/advisories/new) instead of a public issue.

Please include:

- what you found and where (file, endpoint, workflow node)
- steps to reproduce
- the impact you expect

## Secrets

Never commit your `.env` file or any real credentials. If you fork this repository, generate your own secrets with `scripts/init-env.*`.
