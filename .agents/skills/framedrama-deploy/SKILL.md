---
name: framedrama-deploy
description: Check or update the FrameDrama production deployment on its fixed Tencent Cloud server (https://framedrama.nodepass.net). For other explicitly named projects on the same server, perform read-only status, log, or configuration inspection without applying the FrameDrama deployment routine.
---

# FrameDrama Production Deploy

This skill mirrors `.codex/skills/framedrama-deploy` for Antigravity workspace discovery.
Use `.codex/skills/framedrama-deploy/scripts/update.ps1` as the single source of truth for the routine workflow.

## Authorization

- For status, health, logs, or inspection requests, run `-Mode Status` and keep all remote actions read-only.
- Run `-Mode Deploy` only when the current user request explicitly asks to deploy or update production.
- Use `-SkipTests` only when explicitly requested by the user.
- For initial server bootstrap or infrastructure edits (`deploy/docker-compose.yml`, OpenResty proxy, TLS certs, production `.env`, cron, `backup.sh`), explain the exact changes and obtain user confirmation first.

## Invariants

- Never read, print, download, replace, or upload production `.env` as a whole; the script only updates `BACKEND_IMAGE` and `FRONTEND_IMAGE`.
- Connect directly to `43.161.251.55` with SSH proxy/jump disabled.
- Operate only in `/opt/framedrama/deploy` with Compose project `framedrama`. Keep other projects on the server strictly read-only.
- Deploy only a clean Git worktree and committed code, tagged with the 8-char commit SHA.
- Back up PostgreSQL before switching images; stop immediately if any test, build, backup, migration, container check, or public health check fails.

## Commands

```powershell
& '.codex\skills\framedrama-deploy\scripts\update.ps1' -Mode Status
```

```powershell
& '.codex\skills\framedrama-deploy\scripts\update.ps1' -Mode Deploy
```

```powershell
& '.codex\skills\framedrama-deploy\scripts\update.ps1' -Mode Deploy -BuildOnServer
```
