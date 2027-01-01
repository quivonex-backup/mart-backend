# CHANGES.md — current iteration only

## Iteration: 24 — Repair root .gitignore (2027-01-01)

Goal: the committed root `.gitignore` still contained unresolved merge-conflict markers (`<<<<<<< HEAD` / `=======` / `>>>>>>> origin/main`) and an old block that ignored `.gitignore` and `.git/` themselves.

Files changed:
- `.gitignore` (repo root) — replaced with the clean ruleset (same content as `battery_manegement/.gitignore`): Python caches, virtualenvs, `.env*` (but `.env.example` stays tracked), Firebase service-account JSON and key files, SQLite databases, `staticfiles/`, logs, user uploads under `battery_manegement/media/`, test/tool caches, IDE and OS files, `.claude/settings.local.json`.
- `CHANGES.md` — this file.

Behaviour impact: none on the application. Git now ignores the right files; the file itself is tracked.
Migrations: none. Env vars: none.

Verification: no conflict markers remain; `git check-ignore` confirms `.env`, the Firebase JSON, `.venv/`, `db.sqlite3`, `__pycache__` and uploaded media are ignored, while `.env.example` and `.gitignore` are not. No currently tracked file became ignored (no tracked `.env`, Firebase JSON, SQLite or `__pycache__` files).

Remaining (AUDIT S7 leftovers, S8, S10): Shiprocket return-method duplicates/prints, refund/Razorpay webhook gap, stock gaps.
