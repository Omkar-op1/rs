# Saathi PM-AJAY — Render conversion

Install with `pip install -r requirements.txt`, configure `.env` from `.env.example`, then run `uvicorn app.main:app --reload`. API docs: `/docs`; web UI `/`; kiosk UI `/kiosk`.

## Endpoints
- `POST /api/call`: Exotel outbound call request (requires consent, credentials and Postgres).
- `POST /api/sessions`: direct web/mobile assistant session.
- `POST /api/kiosk/sessions`: kiosk session.
- `POST /api/sessions/{id}/messages`: direct text conversation.
- `POST /api/sessions/{id}/finish`: flush profile + conversation to PostgreSQL.
- `GET /api/profile/{id}`, `GET /health`.

## Critical limitation
The original notebook is included as `original_notebook.ipynb`, but the original Exotel <-> Gemini Live audio WebSocket bridge has **not** been ported; `/exotel/media` intentionally closes with an explicit error. Thus the direct web/mobile assistant is implemented, but phone calls will not complete until the original audio bridge is migrated to this app and wired to the in-memory session state. The notebook's dynamically assembled dashboard HTML also was not transplanted pixel-for-pixel; a replacement web/kiosk UI is supplied. Do not treat phone calling or exact original page preservation as complete.

## Persistence/latency design
Messages and profile updates live in process memory during the session; Postgres is read at session start and written on finish. `/api/call` writes an initial row before dialing so a failed call is traceable. This reduces per-turn DB latency but has a data-loss window if Render restarts before finish and does not support multiple instances. Start with one instance; for production use shared Redis plus async durable snapshots/queue or persist on disconnect/error.

## Render
Create a PostgreSQL database and web service. Set `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL`, Exotel credentials, `PUBLIC_BASE_URL` and optional `API_ADMIN_TOKEN`. Render uses `render.yaml`. Change `postgres://` or `postgresql://` DB URLs to asyncpg format automatically in this app. Validate course catalogue against current NSQF/NSDC sources before official use.
