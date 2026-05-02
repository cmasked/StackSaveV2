# StackSave Backend (Step 1)

## Requirements
- Python 3.10+
- A Supabase Postgres database connection URL in `DATABASE_URL`

## Setup
```bash
pip install -r requirements.txt
```

If you're using Playwright scrapers (eBay), install the browser binaries once:

```bash
python -m playwright install chromium
```

Create `.env` (use `.env.example` as a template), then start the API:

```bash
uvicorn app.main:app --reload --port 8000
```

## Seed data
With your `DATABASE_URL` set:

```bash
python -m app.db.seed
```

## API
POST `/analyze-checkout` with:
```json
{"url":"https://www.flipkart.com/product/...","amount":5000,"category":"shopping","user_id":1}
```

