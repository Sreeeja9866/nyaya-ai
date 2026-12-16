# Nyaya AI

Turns an FIR and case facts into a review-ready bail petition (regular or anticipatory)
with every statutory citation verified against a curated knowledge base.

Status: v0.1 in development. See `docs/ARCHITECTURE.md`.

## Dev
```
cd backend
py -3.12 -m venv .venv && .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```
Development and evals use synthetic or anonymised FIRs only. Never commit real case data.
