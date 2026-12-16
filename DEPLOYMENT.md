# Render deployment

The original notebook remains untouched. Render this repository as a Python
Web Service using the following settings:

- **Runtime:** Python (pinned by `.python-version` to 3.12.10; `audioop` is
  required by the Exotel audio bridge and was removed in Python 3.13)
- **Build command:** `python -m pip install --upgrade pip && python -m pip install -r requirements.txt`
- **Start command:** `uvicorn saathi_backend:app --host 0.0.0.0 --port $PORT`

Set these environment variables in Render:

| Variable | Required | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Yes | Google Gemini Live API |
| `MONGODB_URI` | Yes | MongoDB connection string |
| `MONGODB_DATABASE` | No | Database name; defaults to `rozgarsarthi_2` |
| `OPERATOR_API_KEY` | Yes for operator call controls | Secret sent as the `X-Operator-Key` header |
| `RENDER_API_KEY` | Yes for the operator configuration page | Render API key with permission to update this service's environment variables and start deploys |
| `RENDER_SERVICE_ID` | Yes for the operator configuration page | ID of this Render Web Service |
| `EXOTEL_ACCOUNT_SID` | For phone calls | Exotel account |
| `EXOTEL_API_KEY` | For phone calls | Exotel API key |
| `EXOTEL_API_TOKEN` | For phone calls | Exotel API token |
| `EXOTEL_CALLER_ID` | For phone calls | Exotel caller ID |
| `EXOTEL_STREAM_URL` | For phone calls | Public `wss://<render-host>/exotel/media` URL; the backend adds the session ID |
| `EXOTEL_API_BASE` | No | Exotel API base URL; defaults to `https://api.exotel.com` |
| `ALLOWED_ORIGINS` | No | Comma-separated browser origins; defaults to `*` |

The configuration page is intentionally omitted from the operator navigation;
open `/operator/configurations` directly to access it. It can update Gemini,
MongoDB, and Exotel values on the Render service. It requires `RENDER_API_KEY` and
`RENDER_SERVICE_ID` to be set manually in Render first; these bootstrap
credentials cannot be configured from the page. The Render API key is only
used by the backend and should have the minimum service environment-variable
write and deploy permissions. The existing operator API key is still required
for dashboard access.

The page updates environment variables set directly on this service (not
variables inherited from a linked environment group), then explicitly starts a
deployment. Values are sent to Render and are not written to a local file or
MongoDB, and the page never reads them back. Leave a field blank to keep that
variable unchanged. Changes take effect after the deployment completes.

The web and kiosk clients can start a session with
`POST /api/assistant/sessions` or `POST /api/kiosk/start`, respectively. Pass
an optional `beneficiary_id`, profile, intake form, and app-supplied
`prior_context`; the backend also loads the saved profile and recent sessions
from MongoDB using the beneficiary ID or phone number. Continue via the
matching message and form endpoints, then call the session's `/end` endpoint
to persist it. The operator dashboard uses `POST /api/call` and requires the
operator key for call and call-inspection endpoints.

The original voice kiosk page is served at `/kiosk` and streams microphone
audio over `/ws/kiosk` (PCM16 mono, 16 kHz in; PCM16 mono, 24 kHz out).
Integrating applications may set `sessionStorage` keys `saathi.profile`,
`saathi.prior_context`, and `saathi.intake_form` before opening the kiosk.
The WebSocket client also accepts optional `beneficiary_id` and `phone_number`
query parameters, though session storage avoids putting personal identifiers
in the URL. The kiosk saves its kiosk ID and selected language in the session
intake form and persists the full conversation to MongoDB when it ends.

Session state stays in process memory during a conversation and is written to
MongoDB when the session ends, not on each message. Run a single Render
instance with one Uvicorn worker: active assistant connections and the current
operator call are process-local. Horizontal scaling requires shared live
session routing before increasing the instance or worker count.
