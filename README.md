# AI Chat-to-ServiceNow Request Assistant (TCS assignment)

> Work in progress. See `PLANE_PLAN.md` for the build plan; the final README sections
> (architecture, security controls, scenario mapping, data dictionary, evaluation, trade-offs) are listed in Task 8.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install fastapi "uvicorn[standard]" sqlalchemy pydantic pydantic-settings httpx tenacity python-dotenv slowapi openai sentence-transformers pytest pytest-asyncio bandit
cp .env.example .env
python scripts/generate_data.py          # synthetic data (dates relative to today)
cd backend && python -m pytest -q        # tests
uvicorn app.main:app --reload            # http://localhost:8000/docs
```
All data is synthetic (fictional names, @example.com emails, `u_synthetic=true`).
