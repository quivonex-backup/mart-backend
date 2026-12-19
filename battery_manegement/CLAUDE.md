# QNX Mart B2B (Django/DRF) — assistant instructions

1. Start every task by reading `PROJECT_MAIN.md` (architecture/flows) and `CHANGES.md` (current iteration). Open other source files only for the area being changed. Known issues: `AUDIT.md`.
2. Do NOT change existing business logic unless explicitly asked; keep edits minimal and additive. Security fixes that change behaviour need owner approval first.
3. After every change: **replace** `CHANGES.md` with the new iteration (template inside), update the affected sections of `PROJECT_MAIN.md`, and tick fixed items in `AUDIT.md`.
4. Never print or commit secrets (`.env`, `firebase/*.json`). Do not rename the misspelt packages `battery_manegement` / `Franchicies`.
5. Don't touch commented-out legacy blocks or `__pycache__`; never delete migrations.
6. Windows/PowerShell; run from this folder (`..\.venv\Scripts\activate`).
