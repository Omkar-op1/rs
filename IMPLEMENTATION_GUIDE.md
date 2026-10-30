# SAATHI — Call API & Assistant API Integration Guide

This guide shows how to integrate the PM-AJAY Saathi backend into your own operator application (phone calls) and mobile/web applications (real-time assistant access over WebSocket).

All existing panels (operator.html, kiosk.html) and existing REST/WebSocket routes continue to operate unchanged. The new endpoints are additive.

---

## 1. Architecture Overview

```
┌─────────────────┐      HTTP + X-Operator-Key       ┌─────────────────────┐
│  Operator App   │─────────────────────────────────▶│ POST /api/call      │
│  (start/end/    │                                  │ POST /api/end_call  │
│   status/trans) │                                  │ GET  /api/current_call│
└─────────────────┘                                  │ GET  /api/transcript  │
                                                     │ GET  /api/profile     │
                                                     └─────────────────────┘
                                                                  ▲
                                                                  │
┌─────────────────┐      WS / HTTPS                  ┌─────────────────────┐
│ Mobile / Web    │─────────────────────────────────▶│ WS  /ws/assistant   │
│  App (voice)    │                                  │ POST /api/assistant/│
│                 │          (multichannel)          │   sessions          │
└─────────────────┘                                  └─────────────────────┘
```

| Channel | Entry point | Auth | Use case |
|---------|-------------|------|----------|
| Phone (Exotel) | `POST /api/call` | `X-Operator-Key` | Operator initiates an outbound call |
| Kiosk | `WS /ws/kiosk` | none (local) | Walk-up kiosk voice |
| Mobile/Web | `WS /ws/assistant` | none / optional | Real-time assistant over WS |
| Mobile/Web (REST) | `POST /api/assistant/sessions` | optional | Text-based assistant sessions |

---

## 2. Prerequisites / Environment Variables

Set these in your deployment (`.env` or platform env vars):

| Variable | Required for | Example |
|----------|--------------|---------|
| `MONGODB_URI` | All session persistence | `mongodb+srv://...` |
| `MONGODB_DATABASE` | All session persistence | `pmajay_saathi` |
| `GEMINI_API_KEY` | Assistant / kiosk / phone voice | `AIza...` |
| `OPERATOR_API_KEY` | Call API (`/api/call`, `/api/end_call`, etc.) | `sk-op-...` |
| `EXOTEL_ACCOUNT_SID` | Phone calls via Exotel | `exotel...` |
| `EXOTEL_API_KEY` | Phone calls via Exotel | `...` |
| `EXOTEL_API_TOKEN` | Phone calls via Exotel | `...` |
| `EXOTEL_CALLER_ID` | Phone calls via Exotel | `+91XXXXXXXXXX` |
| `EXOTEL_STREAM_URL` | Phone call media WS | `wss://your-backend/exotel/media` |
| `EXOTEL_API_BASE` | Phone calls (optional) | `https://api.exotel.com` |
| `ALLOWED_ORIGINS` | CORS (optional) | `*` or `https://your-app.com` |

Verify the backend is reachable:

```bash
curl https://your-backend/healthz
# => {"status":"ok","mongodb_configured":true,"gemini_configured":true}
```

---

## 3. Authentication

Operator APIs require the header:

```
X-Operator-Key: <OPERATOR_API_KEY>
```

Without a valid key, the backend returns `401`. If `OPERATOR_API_KEY` is not configured on the server, operator APIs return `503`.

The WebSocket (`/ws/assistant`) and REST assistant session APIs do **not** require `X-Operator-Key`; they are intended for end-user mobile/web clients. Session identity is passed in the request body / first WebSocket message.

---

## 4. Call API (Operator Application)

Use these from your operator dashboard to start, monitor, and end phone calls.

### 4.1 Start a call

**Request**
```
POST /api/call
Content-Type: application/json
X-Operator-Key: <OPERATOR_API_KEY>

{
  "phone_number": "+919876543210",
  "beneficiary_id": "BEN-12345",
  "profile": {},
  "intake_form": {},
  "prior_context": {}
}
```

**Success response**
```json
{
  "status": "ok",
  "call_id": "sess_abc123def456"
}
```

The backend dials the number via Exotel and bridges the audio to the assistant.

### 4.2 Check call status

**Request**
```
GET /api/current_call
X-Operator-Key: <OPERATOR_API_KEY>
```

**Response**
```json
{
  "call_id": "sess_abc123def456",
  "status": "active"  // or completed / failed / ended_by_beneficiary
}
```

### 4.3 Get transcript

**Request**
```
GET /api/transcript/sess_abc123def456?since=0
X-Operator-Key: <OPERATOR_API_KEY>
```

**Response**
```json
{
  "status": "ok",
  "chunks": [
    {"seq":1,"speaker":"AGENT","text":"Namaste! I am Saathi...","timestamp":"..."},
    {"seq":2,"speaker":"USER","text":"Hello...","timestamp":"..."}
  ],
  "transcript": [...],
  "last_seq": 2
}
```

Use `since=<last_seq>` to poll for new chunks.

### 4.4 Get beneficiary profile

**Request**
```
GET /api/profile/sess_abc123def456
X-Operator-Key: <OPERATOR_API_KEY>
```

**Response**
```json
{
  "status": "ok",
  "profile": {
    "name": "Ramesh",
    "age": "32",
    "skills": ["tailoring"],
    ...
  },
  "session_status": "in_progress"
}
```

### 4.5 End a call

**Request**
```
POST /api/end_call/sess_abc123def456
X-Operator-Key: <OPERATOR_API_KEY>
```

**Response**
```json
{
  "status": "ok"
}
```

---

## 5. Assistant API (Mobile / Web Application)

### 5.1 REST session lifecycle (text-based)

Start a session:

```
POST /api/assistant/sessions
Content-Type: application/json

{
  "beneficiary_id": "BEN-12345",
  "phone_number": "+919876543210",
  "profile": {},
  "intake_form": {"language": "en"},
  "prior_context": {}
}
```

Response:
```json
{
  "session_id": "sess_xyz789",
  "message": "Greeting text from Saathi...",
  "profile": {},
  "conversation_status": "in_progress"
}
```

Send a message:

```
POST /api/assistant/sessions/sess_xyz789/messages
Content-Type: application/json

{
  "session_id": "sess_xyz789",
  "message": "I am interested in tailoring courses."
}
```

Response:
```json
{
  "session_id": "sess_xyz789",
  "message": "Tailoring is a great option...",
  "profile": {...},
  "conversation_status": "in_progress"
}
```

Update intake form:

```
POST /api/assistant/sessions/sess_xyz789/form
Content-Type: application/json

{
  "session_id": "sess_xyz789",
  "form": {"language": "hi"}
}
```

Get session state:

```
GET /api/assistant/sessions/sess_xyz789
```

End session:

```
POST /api/assistant/sessions/sess_xyz789/end
```

---

### 5.2 WebSocket real-time voice (recommended for mobile/web)

**URL**
```
WSS://your-backend/ws/assistant
```

#### Connection flow

1. Client opens the WebSocket.
2. Client sends the first message as JSON `{"type": "identity", ...}`.
3. Server replies with `{"type": "ready", "session_id": "...", "channel": "web", "profile": {...}}`.
4. Client and server exchange audio/text until the session ends.
5. Server sends `{"type": "ended", ...}` when complete.

#### Identity message (first text frame)

```json
{
  "type": "identity",
  "beneficiary_id": "BEN-12345",
  "phone_number": "+919876543210",
  "channel": "web",
  "profile": {},
  "intake_form": {"language": "en"},
  "prior_context": {}
}
```

`channel` can be `"web"`, `"mobile"`, or `"kiosk"` (defaults to `"web"`).

#### Client → Server messages

| Type | Frame | Description |
|------|-------|-------------|
| `identity` | text (first only) | Session identity & profile |
| `message` | text | Send a text user turn to the assistant |
| `audio` | binary | Raw PCM16 @ 16kHz mono audio |
| `audio` | text | `{"type":"audio","data":"<base64 PCM16>"}` |
| `stop` | text | End the conversation gracefully |

#### Server → Client messages

| Type | Frame | Description |
|------|-------|-------------|
| `ready` | text | Connection established, includes `session_id` |
| `transcript` | text | `{"type":"transcript","speaker":"USER"/"AGENT","text":"..."}` |
| `tool` / `tool_done` | text | Tool execution events (profile save, course search, etc.) |
| `profile` | text | `{"type":"profile","profile":{...}}` on profile updates |
| `audio` | binary | Assistant audio output, PCM16 @ 24kHz mono |
| `turn_complete` | text | End of an assistant turn |
| `interrupted` | text | Assistant was interrupted by user input |
| `ended` | text | Session finished: `{"type":"ended","reason":"...","session_id":"...","profile":{...}}` |
| `error` | text | `{"type":"error","message":"..."}` |

---

## 6. Example Implementations

### 6.1 Python (operator side — Call API)

```python
import requests
import time

BASE = "https://your-backend"
API_KEY = "your-operator-key"
HEADERS = {"X-Operator-Key": API_KEY, "Content-Type": "application/json"}

# Start call
r = requests.post(f"{BASE}/api/call",
    headers=HEADERS,
    json={"phone_number": "+919876543210", "beneficiary_id": "BEN-12345"})
r.raise_for_status()
call_id = r.json()["call_id"]
print("Call started:", call_id)

# Poll for status / transcript
last_seq = 0
while True:
    status = requests.get(f"{BASE}/api/current_call", headers=HEADERS).json()
    print("Status:", status["status"])
    if status["status"] != "active":
        break

    tr = requests.get(f"{BASE}/api/transcript/{call_id}?since={last_seq}",
                      headers=HEADERS).json()
    for c in tr.get("chunks", []):
        print(f"[{c['speaker']}] {c['text']}")
    last_seq = tr.get("last_seq", last_seq)

    time.sleep(1)

# End call
requests.post(f"{BASE}/api/end_call/{call_id}", headers=HEADERS)
```

### 6.2 JavaScript / TypeScript (mobile/web side — WebSocket)

```typescript
type Speaker = "USER" | "AGENT";

interface SaathiClientOptions {
  url: string;
  onReady: (sessionId: string) => void;
  onTranscript: (speaker: Speaker, text: string) => void;
  onAudio: (audio: ArrayBuffer) => void;
  onEnded: (reason: string) => void;
  onError: (msg: string) => void;
}

export class SaathiClient {
  private ws: WebSocket | null = null;
  private sessionId: string | null = null;

  constructor(private opts: SaathiClientOptions) {}

  connect(identity: {
    beneficiary_id?: string;
    phone_number?: string;
    channel?: "web" | "mobile";
    profile?: Record<string, any>;
    intake_form?: Record<string, any>;
  }) {
    this.ws = new WebSocket(this.opts.url);

    this.ws.binaryType = "arraybuffer";

    this.ws.onopen = () => {
      // First message must be identity
      this.ws!.send(JSON.stringify({
        type: "identity",
        ...identity,
        channel: identity.channel ?? "web",
      }));
    };

    this.ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        this.opts.onAudio(event.data);
        return;
      }
      const msg = JSON.parse(event.data);
      switch (msg.type) {
        case "ready":
          this.sessionId = msg.session_id;
          this.opts.onReady(msg.session_id);
          break;
        case "transcript":
          this.opts.onTranscript(msg.speaker as Speaker, msg.text);
          break;
        case "profile":
          // optional: update local profile UI
          break;
        case "ended":
          this.opts.onEnded(msg.reason);
          this.disconnect();
          break;
        case "error":
          this.opts.onError(msg.message);
          break;
      }
    };

    this.ws.onerror = (e) => this.opts.onError("WebSocket error");
    this.ws.onclose = () => { this.ws = null; };
  }

  sendMessage(text: string) {
    this.ws?.send(JSON.stringify({ type: "message", text }));
  }

  sendAudio(pcm16: ArrayBuffer) {
    this.ws?.send(pcm16);
  }

  stop() {
    this.ws?.send(JSON.stringify({ type: "stop" }));
  }

  disconnect() {
    this.ws?.close();
  }
}
```

Usage:

```typescript
const saathi = new SaathiClient({
  url: "wss://your-backend/ws/assistant",
  onReady: (sid) => console.log("Session:", sid),
  onTranscript: (speaker, text) => console.log(speaker, text),
  onAudio: (buf) => playAudio(buf), // feed to <audio> / Web Audio API
  onEnded: (reason) => console.log("Ended:", reason),
  onError: (msg) => console.error(msg),
});

saathi.connect({
  beneficiary_id: "BEN-12345",
  phone_number: "+919876543210",
  channel: "mobile",
  intake_form: { language: "en" },
});

// Later:
saathi.sendMessage("I want to learn tailoring.");
// or feed microphone PCM16 audio:
// saathi.sendAudio(pcm16Buffer);
// saathi.stop();
```

### 6.3 cURL examples

Start call:
```bash
curl -X POST https://your-backend/api/call \
  -H "X-Operator-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"phone_number":"+919876543210","beneficiary_id":"BEN-12345"}'
```

End call:
```bash
curl -X POST https://your-backend/api/end_call/sess_abc123 \
  -H "X-Operator-Key: YOUR_KEY"
```

Get transcript:
```bash
curl "https://your-backend/api/transcript/sess_abc123?since=0" \
  -H "X-Operator-Key: YOUR_KEY"
```

---

## 7. Keeping Existing Panels Operating

The following are **unchanged** and continue to work alongside the new integration:

| Panel / Route | Purpose |
|---------------|---------|
| `/operator` | Operator dashboard (call control, transcript, profile panels) |
| `/kiosk` | Walk-up kiosk voice screen |
| `WS /ws/kiosk` | Kiosk real-time voice |
| `WS /exotel/media` | Exotel phone media bridge |
| `POST /api/call` | Operator-initiated phone calls |
| `POST /api/end_call/{call_id}` | Operator ends call |
| `GET /api/current_call` | Operator call status |
| `GET /api/transcript/{call_id}` | Operator transcript polling |
| `GET /api/profile/{call_id}` | Operator profile polling |
| `POST /api/assistant/sessions*` | REST assistant sessions (web channel) |

Your operator application can keep using `operator.html` (or its equivalent) with the `X-Operator-Key` headers exactly as before. The new `/ws/assistant` endpoint is additive and does not modify any existing route behavior.

---

## 8. Error Handling & Status Codes

| Code | Meaning | Action |
|------|---------|--------|
| `400` | Bad request / session ID mismatch | Fix request body |
| `401` | Invalid or missing `X-Operator-Key` | Provide valid operator key |
| `404` | Session not found | Use a valid `call_id` / `session_id` |
| `409` | Session already ended | Start a new session |
| `422` | Empty message | Send non-empty text/audio |
| `502` | Exotel request failed | Check Exotel credentials / network |
| `503` | Service not configured (Mongo / Gemini / Exotel / Operator key) | Configure required env vars |
| `500` | Server error | Retry or contact backend admin |

WebSocket errors arrive as text frames:
```json
{"type": "error", "message": "The assistant connection was interrupted."}
```

After an `error` frame, the server typically closes with `{"type": "ended", ...}`.

---

## 9. Deployment Checklist

- [ ] `MONGODB_URI` and `MONGODB_DATABASE` set
- [ ] `GEMINI_API_KEY` set (assistant voice requires it)
- [ ] `OPERATOR_API_KEY` set and shared with the operator app
- [ ] For phone calls: `EXOTEL_*` variables set and `EXOTEL_STREAM_URL` points to this backend's `/exotel/media`
- [ ] `ALLOWED_ORIGINS` includes your mobile/web app domains (CORS)
- [ ] Test `GET /healthz` returns `mongodb_configured: true` and `gemini_configured: true`
- [ ] Test `POST /api/call` with `X-Operator-Key`
- [ ] Test `WS /ws/assistant` identity → ready → message/audio → ended flow

---

## 10. Summary of New Endpoints

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `WS` | `/ws/assistant` | none | Mobile/web real-time assistant (voice + text) |
| `POST` | `/api/assistant/sessions` | optional | Start a text assistant session |
| `POST` | `/api/assistant/sessions/{id}/messages` | optional | Send a message to the assistant |
| `POST` | `/api/assistant/sessions/{id}/form` | optional | Update intake form |
| `POST` | `/api/assistant/sessions/{id}/end` | optional | End an assistant session |
| `GET` | `/api/assistant/sessions/{id}` | optional | Get assistant session state |

All operator call APIs remain unchanged and require `X-Operator-Key`.
