Project: QNX Mart B2B (Django 5.2 + DRF backend, MySQL, Redis, JWT). Code is in battery_manegement/.

WORKFLOW (always follow):
1. Before any task, read only PROJECT_MAIN.md (architecture and flows) and CHANGES.md (current iteration). Read AUDIT.md only for known issues. Open other source files only for the area being changed. Do not re-scan the whole project.
2. Do NOT change existing business logic unless I explicitly ask. Make minimal, additive, reversible edits with no drive-by refactors. If a fix changes behaviour (for example adding auth to a public endpoint), ask me first.
3. After every change:
   - REPLACE the contents of CHANGES.md with the new iteration (do not append). Use the template in the file: goal, files changed, behaviour impact, migrations, env vars, API changes, how verified, AUDIT items resolved.
   - Update only the affected sections of PROJECT_MAIN.md (new app, endpoint, model, flow or env var).
   - Tick or remove the fixed items in AUDIT.md.
4. Never print or commit secrets (.env, firebase/*.json, API keys). Never delete migrations. Never rename the packages battery_manegement or Franchicies. Ignore commented-out legacy blocks and __pycache__.
5. Match the existing style of the file you edit: class-based APIView, POST-heavy endpoints, and that file's response shape.
6. Environment: Windows PowerShell. Run commands from battery_manegement/ and activate with ..\.venv\Scripts\activate. Only commit when I ask.
7. If you have new ideas for easier development, suggest them briefly at the end. Do not implement them unasked.
