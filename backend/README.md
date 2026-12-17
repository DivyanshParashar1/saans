# Saans Check backend

Data model and storage for the app and its two agents. See `docs/DATA_MODEL.md` for the design.

| Path | What |
|---|---|
| `saans/models/` | Pydantic models for every item: people and places, visits (findings with provenance, rules result, assessment, referral, MO review, follow-up), visit events |
| `saans/db/tables.py` | The seven tables and their indexes (single source; `infra/template.yaml` is checked against it) |
| `saans/db/repo.py` | `Store`: one method per access pattern (find child, start visit, MO board, follow-ups due …) |
| `saans/history.py` | Child history summary and derived conditions |

```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q     # uses moto's in-memory DynamoDB, no AWS calls
```

Tables are named `saans-{stage}-{name}` (`SAANS_STAGE`, default `dev`) and live in **ap-southeast-2**.
