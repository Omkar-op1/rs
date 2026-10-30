# PM-AJAY Saathi API Integration Guide

This guide explains how to integrate the **Call API Endpoint** (for phone calls via Exotel) and **Direct Assistant Access Endpoint** (for direct AI assistant access) into other applications.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Call API Endpoint (Phone/Exotel Integration)](#call-api-endpoint-phoneexotel-integration)
3. [Direct Assistant Access Endpoint](#direct-assistant-access-endpoint)
4. [Authentication & Security](#authentication--security)
5. [WebSocket Protocol](#websocket-protocol)
6. [Frontend Integration](#frontend-integration)
7. [Error Handling & Monitoring](#error-handling--monitoring)
8. [Deployment Considerations](#deployment-considerations)

---

## Architecture Overview

The PM-AJAY Saathi system consists of:

```
┌─────────────────────────────────────────────────────────────────┐
│                        APPLICATIONS                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │  Phone App   │  │  Web App     │  │  Kiosk App           │  │
│  │  (Exotel)    │  │  (Direct)    │  │  (Touch Screen)      │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬────────────┘  │
└─────────┼─────────────────┼─────────────────────┼───────────────┘
          │                 │                     │
          ▼                 ▼                     ▼
┌─────────────────────────────────────────────────────────────────┐
│                      FASTAPI BACKEND                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │ /call        │  │ /ws/assistant│  │ /ws/kiosk            │  │
│  │ (Exotel      │  │ (Direct      │  │ (Kiosk WebSocket)    │  │
│  │  webhook)    │  │  Assistant)  │  │                      │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬────────────┘  │
└─────────┼─────────────────┼─────────────────────┼───────────────┘
          │                 │                     │
          ▼                 ▼                     ▼
┌─────────────────────────────────────────────────────────────────┐
│                    GEMINI LIVE SESSION                           │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │ Phone        │  │ Direct       │  │ Kiosk                │  │
│  │ Session      │  │ Session      │  │ Session              │  │
│  └──────────────┘  └──────────────┘  └──────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
          │                 │                     │
          ▼                 ▼                     ▼
┌─────────────────────────────────────────────────────────────────┐
│                    SHARED SERVICES                               │
│  • SQLite Database (profiles, calls, transcripts)              │
│  • Tool Functions (profile update, course search, etc.)        │
│  • Structured Logging                                           │
└─────────────────────────────────────────────────────────────────┘
```

---

## Call API Endpoint (Phone/Exotel Integration)

### Overview

The Call API endpoint handles incoming phone calls via Exotel webhook. It creates a Gemini Live session for voice interaction over telephone.

### Endpoint: `POST /call`

#### Request (Exotel Webhook)

```json
{
  "CallSid": "exotel_call_sid_123",
  "From": "+919876543210",
  "To": "+918001234567",
  "CallStatus": "ringing",
  "Direction": "inbound",
  "ApiVersion": "2018-08-01"
}
```

#### Response (TwiML)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="wss://your-domain.com/ws/call?call_sid=exotel_call_sid_123" />
  </Connect>
</Response>
```

### Implementation

```python
# backend/main.py
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
import twilio.twiml.voice_response as twiml
import uuid
import asyncio

app = FastAPI()

# Store active calls
ACTIVE_CALLS = {}

@app.post("/call")
async def handle_exotel_call(request: Request):
    """Handle incoming Exotel call webhook"""
    form = await request.form()
    
    call_sid = form.get("CallSid")
    from_number = form.get("From")
    to_number = form.get("To")
    call_status = form.get("CallStatus")
    
    # Create unique call ID
    call_id = f"call-{call_sid}-{uuid.uuid4().hex[:8]}"
    
    # Store call metadata
    ACTIVE_CALLS[call_id] = {
        "call_sid": call_sid,
        "from": from_number,
        "to": to_number,
        "status": call_status,
        "stage": "greeting",
        "profile": {},
        "should_end": False
    }
    
    # Generate TwiML response to connect to WebSocket
    response = twiml.VoiceResponse()
    connect = response.connect()
    stream_url = f"wss://{request.headers.get('host')}/ws/call?call_id={call_id}"
    connect.stream(url=stream_url)
    
    return Response(content=str(response), media_type="application/xml")

@app.websocket("/ws/call")
async def call_websocket(websocket: WebSocket):
    """WebSocket for phone call audio streaming"""
    await websocket.accept()
    
    call_id = websocket.query_params.get("call_id")
    if not call_id or call_id not in ACTIVE_CALLS:
        await websocket.close(code=4004)
        return
    
    call_data = ACTIVE_CALLS[call_id]
    
    try:
        # Initialize Gemini Live session for phone
        async with PhoneGeminiSession(call_id) as gemini:
            # Handle bidirectional audio streaming
            await handle_call_audio(websocket, gemini, call_id)
    except Exception as e:
        logger.error(f"Call error: {e}")
    finally:
        # Cleanup
        mark_call_status(call_id, "completed")
        ACTIVE_CALLS.pop(call_id, None)
```

### PhoneGeminiSession Class

```python
class PhoneGeminiSession(GeminiLiveSession):
    """Gemini Live session optimized for phone calls (8kHz/16kHz audio)"""
    
    def __init__(self, call_id: str):
        super().__init__(call_id)
    
    async def __aenter__(self):
        self._context = gemini_client.aio.live.connect(
            model=GEMINI_MODEL,
            config=types.LiveConnectConfig(
                response_modalities=["AUDIO"],
                system_instruction=PHONE_SYSTEM_PROMPT,
                tools=TOOLS,
                input_audio_transcription=types.AudioTranscriptionConfig(),
                output_audio_transcription=types.AudioTranscriptionConfig(),
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name="Aoede"
                        )
                    )
                ),
            ),
        )
        self.session = await self._context.__aenter__()
        
        # Send initial greeting
        await self.session.send_client_content(
            turns={
                "role": "user",
                "parts": [{
                    "text": "A caller has just connected. Greet them warmly as Saathi, "
                           "the PM-AJAY assistant, and ask for their name to begin."
                }],
            },
            turn_complete=True,
        )
        return self
```

### Audio Handling for Phone Calls

```python
async def handle_call_audio(websocket: WebSocket, gemini: PhoneGeminiSession, call_id: str):
    """Handle bidirectional audio between Exotel and Gemini"""
    
    async def exotel_to_gemini():
        """Receive audio from Exotel (8kHz μ-law) → convert → send to Gemini"""
        try:
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                
                # Exotel sends base64 encoded μ-law audio
                if "bytes" in msg:
                    audio_data = base64.b64decode(msg["bytes"])
                    # Convert μ-law 8kHz → PCM16 16kHz for Gemini
                    pcm16_16khz = convert_mulaw_to_pcm16(audio_data, 8000, 16000)
                    await gemini.send_audio(pcm16_16khz)
                    
        except WebSocketDisconnect:
            pass
    
    async def gemini_to_exotel():
        """Receive audio from Gemini (24kHz PCM16) → convert → send to Exotel"""
        try:
            async for response in gemini.session.receive():
                # Handle tool calls, transcripts, etc.
                # ...
                
                # Handle model audio output
                model_turn = getattr(response, "server_content", None)
                if model_turn and getattr(model_turn, "model_turn", None):
                    for part in model_turn.model_turn.parts:
                        inline_data = getattr(part, "inline_data", None)
                        if inline_data and inline_data.data:
                            # Convert 24kHz PCM16 → μ-law 8kHz for Exotel
                            mulaw_8khz = convert_pcm16_to_mulaw(
                                inline_data.data, 24000, 8000
                            )
                            # Send as base64
                            await websocket.send_text(json.dumps({
                                "event": "media",
                                "media": {
                                    "payload": base64.b64encode(mulaw_8khz).decode()
                                }
                            }))
        except Exception as e:
            logger.error(f"Gemini to Exotel error: {e}")
    
    # Run both directions concurrently
    await asyncio.gather(
        exotel_to_gemini(),
        gemini_to_exotel(),
        return_exceptions=True
    )
```

### Audio Conversion Utilities

```python
import audioop
import numpy as np

def convert_mulaw_to_pcm16(mulaw_data: bytes, in_rate: int, out_rate: int) -> bytes:
    """Convert μ-law audio to PCM16 at target sample rate"""
    # μ-law → linear PCM16
    pcm16 = audioop.ulaw2lin(mulaw_data, 2)
    
    # Resample if needed
    if in_rate != out_rate:
        pcm16 = resample_audio(pcm16, in_rate, out_rate)
    
    return pcm16

def convert_pcm16_to_mulaw(pcm16_data: bytes, in_rate: int, out_rate: int) -> bytes:
    """Convert PCM16 audio to μ-law at target sample rate"""
    # Resample if needed
    if in_rate != out_rate:
        pcm16_data = resample_audio(pcm16_data, in_rate, out_rate)
    
    # Linear PCM16 → μ-law
    return audioop.lin2ulaw(pcm16_data, 2)

def resample_audio(audio_data: bytes, in_rate: int, out_rate: int) -> bytes:
    """Resample audio using scipy or simple linear interpolation"""
    # Convert to numpy array
    audio_array = np.frombuffer(audio_data, dtype=np.int16)
    
    # Calculate resample ratio
    ratio = out_rate / in_rate
    out_length = int(len(audio_array) * ratio)
    
    # Simple linear interpolation (use scipy.signal.resample for production)
    indices = np.linspace(0, len(audio_array) - 1, out_length)
    resampled = np.interp(indices, np.arange(len(audio_array)), audio_array)
    
    return resampled.astype(np.int16).tobytes()
```

---

## Direct Assistant Access Endpoint

### Overview

The Direct Assistant Access endpoint allows web/mobile applications to connect directly to the AI assistant via WebSocket, without phone infrastructure. This is used for:
- Web chat interfaces
- Mobile apps
- Testing/debugging
- Custom integrations

### Endpoint: `GET /ws/assistant`

#### Connection

```javascript
// Client-side connection
const ws = new WebSocket('wss://your-domain.com/ws/assistant?session_id=abc123&lang=en');
ws.binaryType = 'arraybuffer';
```

#### Query Parameters

| Parameter | Required | Description |
|-----------|----------|-------------|
| `session_id` | Yes | Unique session identifier (generate client-side) |
| `lang` | No | Language code: `en`, `hi`, `mr` (default: `en`) |
| `user_id` | No | Optional user identifier for personalization |
| `context` | No | JSON string with initial context |

### Implementation

```python
@app.websocket("/ws/assistant")
async def assistant_websocket(websocket: WebSocket):
    """Direct assistant access via WebSocket"""
    await websocket.accept()
    
    # Parse query parameters
    session_id = websocket.query_params.get("session_id", f"direct-{uuid.uuid4().hex[:12]}")
    lang = websocket.query_params.get("lang", "en")
    user_id = websocket.query_params.get("user_id")
    context_str = websocket.query_params.get("context", "{}")
    
    try:
        context = json.loads(context_str)
    except json.JSONDecodeError:
        context = {}
    
    # Create or retrieve session
    if session_id not in ASSISTANT_SESSIONS:
        ASSISTANT_SESSIONS[session_id] = {
            "user_id": user_id,
            "lang": lang,
            "context": context,
            "stage": "greeting",
            "profile": {},
            "should_end": False,
            "created_at": time.time()
        }
    
    session_data = ASSISTANT_SESSIONS[session_id]
    
    try:
        # Initialize Gemini session for direct access
        async with DirectGeminiSession(session_id, lang) as gemini:
            await handle_assistant_messages(websocket, gemini, session_id)
    except Exception as e:
        logger.error(f"Assistant error: {e}")
        await websocket.send_json({"type": "error", "message": str(e)})
    finally:
        # Cleanup old sessions (older than 1 hour)
        cleanup_old_sessions()
```

### DirectGeminiSession Class

```python
class DirectGeminiSession(GeminiLiveSession):
    """Gemini Live session for direct assistant access (text + audio)"""
    
    def __init__(self, session_id: str, lang: str = "en"):
        super().__init__(session_id)
        self.lang = lang
        self.lang_name = {"en": "English", "hi": "Hindi", "mr": "Marathi"}.get(lang, "English")
    
    async def __aenter__(self):
        system_prompt = DIRECT_ASSISTANT_PROMPT.replace("{LANG}", self.lang_name)
        
        self._context = gemini_client.aio.live.connect(
            model=GEMINI_MODEL,
            config=types.LiveConnectConfig(
                response_modalities=["AUDIO", "TEXT"],  # Support both text and audio
                system_instruction=system_prompt,
                tools=TOOLS,
                input_audio_transcription=types.AudioTranscriptionConfig(),
                output_audio_transcription=types.AudioTranscriptionConfig(),
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name="Aoede"
                        )
                    )
                ),
            ),
        )
        self.session = await self._context.__aenter__()
        
        # Send initial context if provided
        initial_context = ASSISTANT_SESSIONS.get(self.call_id, {}).get("context", {})
        if initial_context:
            await self.session.send_client_content(
                turns={
                    "role": "user",
                    "parts": [{
                        "text": f"Context: {json.dumps(initial_context)}. "
                               f"Greet the user in {self.lang_name} and ask how you can help."
                    }],
                },
                turn_complete=True,
            )
        else:
            await self.session.send_client_content(
                turns={
                    "role": "user",
                    "parts": [{
                        "text": f"Greet the user in {self.lang_name} as Saathi, "
                               "the PM-AJAY assistant, and ask how you can help."
                    }],
                },
                turn_complete=True,
            )
        return self
```

### Message Handling

```python
async def handle_assistant_messages(websocket: WebSocket, gemini: DirectGeminiSession, session_id: str):
    """Handle bidirectional messaging for direct assistant access"""
    
    finish = asyncio.Event()
    
    async def client_to_gemini():
        """Handle incoming messages from client"""
        try:
            while not finish.is_set():
                msg = await websocket.receive()
                
                if msg["type"] == "websocket.disconnect":
                    finish.set()
                    break
                
                # Handle text messages
                if "text" in msg:
                    try:
                        data = json.loads(msg["text"])
                        await handle_client_message(data, gemini, session_id)
                    except json.JSONDecodeError:
                        # Treat as plain text user message
                        await gemini.send_text(msg["text"])
                
                # Handle binary audio
                elif "bytes" in msg:
                    # Client sends 16kHz PCM16
                    await gemini.send_audio(msg["bytes"])
                    
        except Exception as e:
            logger.error(f"Client to Gemini error: {e}")
            finish.set()
    
    async def gemini_to_client():
        """Handle responses from Gemini"""
        try:
            async for response in gemini.session.receive():
                # Handle tool calls
                tool_call = getattr(response, "tool_call", None)
                if tool_call and getattr(tool_call, "function_calls", None):
                    for fc in tool_call.function_calls:
                        result = execute_tool_call(session_id, fc.name, dict(fc.args))
                        await gemini.send_tool_response(fc.id, fc.name, result)
                        # Notify client of tool execution
                        await websocket.send_json({
                            "type": "tool_result",
                            "tool": fc.name,
                            "result": result
                        })
                
                # Handle text responses
                server_content = getattr(response, "server_content", None)
                if server_content:
                    # Text output
                    output_tx = getattr(server_content, "output_transcription", None)
                    if output_tx and getattr(output_tx, "text", None):
                        await websocket.send_json({
                            "type": "transcript",
                            "speaker": "AGENT",
                            "text": output_tx.text
                        })
                    
                    # Audio output (24kHz PCM16)
                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn:
                        for part in getattr(model_turn, "parts", []) or []:
                            inline_data = getattr(part, "inline_data", None)
                            if inline_data and inline_data.data:
                                await websocket.send_bytes(inline_data.data)
                    
                    # Turn complete
                    if getattr(server_content, "turn_complete", False):
                        await websocket.send_json({"type": "turn_complete"})
                        
                        # Check if session should end
                        if ASSISTANT_SESSIONS.get(session_id, {}).get("should_end"):
                            finish.set()
                            break
                            
        except Exception as e:
            logger.error(f"Gemini to client error: {e}")
            finish.set()
    
    await asyncio.gather(client_to_gemini(), gemini_to_client(), return_exceptions=True)
```

### Client Message Types

```python
async def handle_client_message(data: dict, gemini: DirectGeminiSession, session_id: str):
    """Process incoming client messages"""
    msg_type = data.get("type")
    
    if msg_type == "text":
        # User text message
        await gemini.send_text(data.get("text", ""))
        
    elif msg_type == "audio_start":
        # Client starting audio stream
        pass  # Audio frames will follow as binary messages
        
    elif msg_type == "audio_end":
        # Client finished audio input
        await gemini.send_audio_end()
        
    elif msg_type == "stop":
        # User wants to end session
        ASSISTANT_SESSIONS[session_id]["should_end"] = True
        await gemini.send_text("The user wants to end the conversation. Say goodbye and call end_call.")
        
    elif msg_type == "context_update":
        # Update session context
        ASSISTANT_SESSIONS[session_id]["context"].update(data.get("context", {}))
        
    elif msg_type == "get_profile":
        # Request current profile
        profile = get_profile(session_id)
        await websocket.send_json({"type": "profile", "profile": profile})
```

---

## Authentication & Security

### API Key Authentication

```python
from fastapi import Depends, HTTPException, Header
from typing import Optional

API_KEYS = {
    "your-api-key-here": {"name": "production", "rate_limit": 100},
    "dev-api-key": {"name": "development", "rate_limit": 10},
}

async def verify_api_key(x_api_key: Optional[str] = Header(None)):
    if not x_api_key or x_api_key not in API_KEYS:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return API_KEYS[x_api_key]

# Apply to endpoints
@app.post("/call", dependencies=[Depends(verify_api_key)])
async def handle_exotel_call(...):
    ...

@app.websocket("/ws/assistant")
async def assistant_websocket(websocket: WebSocket, api_key: str = Depends(verify_api_key)):
    ...
```

### JWT Token Authentication (Alternative)

```python
import jwt
from datetime import datetime, timedelta

SECRET_KEY = "your-secret-key"
ALGORITHM = "HS256"

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(hours=24))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def verify_token(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    
    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
```

### WebSocket Authentication

```python
@app.websocket("/ws/assistant")
async def assistant_websocket(
    websocket: WebSocket,
    token: str = Query(...),  # Pass token as query param for WebSocket
):
    # Verify token before accepting
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = payload.get("sub")
    except jwt.PyJWTError:
        await websocket.close(code=4001, reason="Invalid token")
        return
    
    await websocket.accept()
    # ... rest of handler
```

---

## WebSocket Protocol

### Message Types (Client → Server)

```typescript
// Text messages (JSON)
interface ClientMessage {
  type: 'text' | 'audio_start' | 'audio_end' | 'stop' | 'context_update' | 'get_profile';
  text?: string;           // For type='text'
  context?: Record<string, any>;  // For type='context_update'
}

// Binary messages
// Raw PCM16 audio at 16kHz (for direct assistant) or 8kHz μ-law (for phone)
```

### Message Types (Server → Client)

```typescript
interface ServerMessage {
  type: 'ready' | 'transcript' | 'profile' | 'tool' | 'tool_result' | 
        'turn_complete' | 'ended' | 'error';
  
  // For type='ready'
  session_id?: string;
  
  // For type='transcript'
  speaker?: 'USER' | 'AGENT';
  text?: string;
  
  // For type='profile'
  profile?: BeneficiaryProfile;
  
  // For type='tool' / 'tool_result'
  tool?: string;
  result?: any;
  
  // For type='ended'
  reason?: 'completed' | 'stopped' | 'timeout' | 'error';
  profile?: BeneficiaryProfile;
  
  // For type='error'
  message?: string;
}
```

### Audio Format Specifications

| Endpoint | Input Format | Output Format |
|----------|--------------|---------------|
| `/ws/call` (Phone) | 8kHz μ-law (base64) | 8kHz μ-law (base64) |
| `/ws/kiosk` (Kiosk) | 16kHz PCM16 (binary) | 24kHz PCM16 (binary) |
| `/ws/assistant` (Direct) | 16kHz PCM16 (binary) | 24kHz PCM16 (binary) + Text |

---

## Frontend Integration

### React Hook for Direct Assistant

```typescript
// hooks/useSaathiAssistant.ts
import { useState, useEffect, useRef, useCallback } from 'react';

interface UseSaathiAssistantOptions {
  sessionId?: string;
  language?: 'en' | 'hi' | 'mr';
  userId?: string;
  context?: Record<string, any>;
  onTranscript?: (speaker: 'USER' | 'AGENT', text: string) => void;
  onProfileUpdate?: (profile: BeneficiaryProfile) => void;
  onToolCall?: (tool: string, result: any) => void;
  onEnd?: (reason: string, profile: BeneficiaryProfile) => void;
  onError?: (error: string) => void;
}

export function useSaathiAssistant(options: UseSaathiAssistantOptions) {
  const [connected, setConnected] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [listening, setListening] = useState(false);
  
  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioWorkletRef = useRef<AudioWorkletNode | null>(null);
  
  const connect = useCallback(async () => {
    const sessionId = options.sessionId || `web-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
    const params = new URLSearchParams({
      session_id: sessionId,
      lang: options.language || 'en',
      ...(options.userId && { user_id: options.userId }),
      ...(options.context && { context: JSON.stringify(options.context) })
    });
    
    const ws = new WebSocket(`wss://your-domain.com/ws/assistant?${params}`);
    ws.binaryType = 'arraybuffer';
    
    ws.onopen = () => {
      setConnected(true);
      // Request microphone access
      startAudioCapture(ws);
    };
    
    ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        // Audio playback
        playAudio(event.data);
      } else {
        const msg = JSON.parse(event.data);
        handleServerMessage(msg);
      }
    };
    
    ws.onclose = () => setConnected(false);
    ws.onerror = (err) => options.onError?.(err.message);
    
    wsRef.current = ws;
  }, [options]);
  
  const handleServerMessage = (msg: ServerMessage) => {
    switch (msg.type) {
      case 'transcript':
        options.onTranscript?.(msg.speaker!, msg.text!);
        break;
      case 'profile':
        options.onProfileUpdate?.(msg.profile!);
        break;
      case 'tool_result':
        options.onToolCall?.(msg.tool!, msg.result);
        break;
      case 'ended':
        options.onEnd?.(msg.reason!, msg.profile!);
        disconnect();
        break;
      case 'error':
        options.onError?.(msg.message!);
        break;
    }
  };
  
  const startAudioCapture = async (ws: WebSocket) => {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    });
    mediaStreamRef.current = stream;
    
    const ctx = new AudioContext({ sampleRate: 16000 });
    audioContextRef.current = ctx;
    
    // Load audio worklet for PCM capture
    await ctx.audioWorklet.addModule('/pcm-capture-worklet.js');
    const node = new AudioWorkletNode(ctx, 'pcm-capture');
    node.port.onmessage = (e) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(e.data); // Send PCM16 binary
      }
    };
    
    const source = ctx.createMediaStreamSource(stream);
    source.connect(node);
    node.connect(ctx.destination);
    audioWorkletRef.current = node;
  };
  
  const playAudio = async (arrayBuffer: ArrayBuffer) => {
    const ctx = audioContextRef.current || new AudioContext({ sampleRate: 24000 });
    audioContextRef.current = ctx;
    
    const i16 = new Int16Array(arrayBuffer);
    const f32 = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) {
      f32[i] = i16[i] / 32768;
    }
    
    const buffer = ctx.createBuffer(1, f32.length, 24000);
    buffer.copyToChannel(f32, 0);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    source.start();
  };
  
  const sendText = useCallback((text: string) => {
    wsRef.current?.send(JSON.stringify({ type: 'text', text }));
  }, []);
  
  const stop = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'stop' }));
  }, []);
  
  const disconnect = useCallback(() => {
    wsRef.current?.close();
    mediaStreamRef.current?.getTracks().forEach(t => t.stop());
    audioContextRef.current?.close();
  }, []);
  
  useEffect(() => {
    connect();
    return () => disconnect();
  }, [connect, disconnect]);
  
  return { connected, speaking, listening, sendText, stop, disconnect };
}
```

### Audio Worklet (pcm-capture-worklet.js)

```javascript
// public/pcm-capture-worklet.js
class PCMCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = [];
    this.bufferSize = 0;
  }
  
  process(inputs) {
    const input = inputs[0];
    if (input && input[0]) {
      const channel = input[0];
      this.buffer.push(new Float32Array(channel));
      this.bufferSize += channel.length;
      
      // Send in chunks of ~2048 samples (~128ms at 16kHz)
      if (this.bufferSize >= 2048) {
        const merged = new Float32Array(this.bufferSize);
        let offset = 0;
        for (const chunk of this.buffer) {
          merged.set(chunk, offset);
          offset += chunk.length;
        }
        this.buffer = [];
        this.bufferSize = 0;
        this.port.postMessage(merged, [merged.buffer]);
      }
    }
    return true;
  }
}

registerProcessor('pcm-capture', PCMCapture);
```

---

## Error Handling & Monitoring

### Structured Logging

```python
import structlog

logger = structlog.get_logger()

# Log levels
logger.info("CALL_START", call_id=call_id, from_number=from_number)
logger.warn("AUDIO_QUALITY_LOW", call_id=call_id, snr=snr_value)
logger.error("GEMINI_CONNECTION_FAILED", call_id=call_id, error=str(e))
```

### Health Check Endpoint

```python
@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "active_calls": len(ACTIVE_CALLS),
        "active_assistant_sessions": len(ASSISTANT_SESSIONS),
        "active_kiosk_sessions": len(KIOSK_SESSIONS),
        "gemini_connected": gemini_client is not None,
        "database": "connected" if check_db() else "disconnected"
    }
```

### Metrics Collection

```python
from prometheus_client import Counter, Histogram, Gauge

CALLS_TOTAL = Counter('saathi_calls_total', 'Total calls', ['type', 'status'])
CALL_DURATION = Histogram('saathi_call_duration_seconds', 'Call duration')
ACTIVE_SESSIONS = Gauge('saathi_active_sessions', 'Active sessions', ['type'])
TOOL_CALLS = Counter('saathi_tool_calls_total', 'Tool calls', ['tool', 'status'])

# In your handlers:
CALLS_TOTAL.labels(type='phone', status='completed').inc()
CALL_DURATION.observe(duration)
ACTIVE_SESSIONS.labels(type='assistant').inc()
```

---

## Deployment Considerations

### Environment Variables

```bash
# .env
GEMINI_API_KEY=your-gemini-api-key
EXOTEL_ACCOUNT_SID=your-exotel-sid
EXOTEL_AUTH_TOKEN=your-exotel-token
EXOTEL_PHONE_NUMBER=+918001234567
DATABASE_URL=sqlite:///./saathi.db
API_KEY=your-api-key
JWT_SECRET=your-jwt-secret
PUBLIC_URL=https://your-domain.com
```

### Docker Configuration

```dockerfile
# Dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### Docker Compose

```yaml
# docker-compose.yml
version: '3.8'

services:
  api:
    build: .
    ports:
      - "8000:8000"
    environment:
      - GEMINI_API_KEY=${GEMINI_API_KEY}
      - EXOTEL_ACCOUNT_SID=${EXOTEL_ACCOUNT_SID}
      - EXOTEL_AUTH_TOKEN=${EXOTEL_AUTH_TOKEN}
      - DATABASE_URL=sqlite:///./data/saathi.db
    volumes:
      - ./data:/app/data
    restart: unless-stopped
  
  nginx:
    image: nginx:alpine
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf
      - ./certs:/etc/nginx/certs
    depends_on:
      - api
```

### Nginx Configuration (WebSocket Support)

```nginx
# nginx.conf
events {
    worker_connections 1024;
}

http {
    upstream api {
        server api:8000;
    }
    
    server {
        listen 80;
        listen 443 ssl http2;
        server_name your-domain.com;
        
        ssl_certificate /etc/nginx/certs/fullchain.pem;
        ssl_certificate_key /etc/nginx/certs/privkey.pem;
        
        # WebSocket support
        location /ws/ {
            proxy_pass http://api;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_read_timeout 86400;
            proxy_send_timeout 86400;
        }
        
        location / {
            proxy_pass http://api;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
        }
    }
}
```

### Scaling Considerations

1. **Horizontal Scaling**: Run multiple API instances behind a load balancer
2. **Session Affinity**: Use sticky sessions for WebSocket connections
3. **Redis for Session Storage**: Replace in-memory `ACTIVE_CALLS`/`ASSISTANT_SESSIONS` with Redis
4. **Database Connection Pooling**: Use asyncpg with connection pooling for PostgreSQL
5. **Rate Limiting**: Implement per-user/IP rate limiting

```python
# Redis session storage example
import redis.asyncio as redis

redis_client = redis.from_url("redis://redis:6379")

async def store_session(session_id: str, data: dict):
    await redis_client.setex(f"session:{session_id}", 3600, json.dumps(data))

async def get_session(session_id: str) -> dict:
    data = await redis_client.get(f"session:{session_id}")
    return json.loads(data) if data else None
```

---

## Quick Start Checklist

### For Phone Integration (Exotel)
- [ ] Configure Exotel webhook URL to `POST /call`
- [ ] Set up Exotel Stream URL to `wss://your-domain.com/ws/call`
- [ ] Configure audio format: 8kHz μ-law
- [ ] Test with Exotel test call

### For Direct Assistant Access
- [ ] Implement WebSocket client in your frontend
- [ ] Handle audio capture/playback (16kHz in, 24kHz out)
- [ ] Implement message handlers for transcript, profile, tools
- [ ] Add authentication (API key or JWT)
- [ ] Test with browser microphone

### For Kiosk Integration
- [ ] Serve `/kiosk` HTML page
- [ ] Connect to `wss://your-domain.com/ws/kiosk`
- [ ] Handle kiosk-specific messages (profile updates, recommendations)
- [ ] Test on touch-screen device with microphone

---

## Support & Troubleshooting

### Common Issues

| Issue | Cause | Solution |
|-------|-------|----------|
| WebSocket connection fails | Firewall/proxy blocking WS | Ensure proxy supports WebSocket upgrade |
| No audio from assistant | Audio context not resumed | Call `audioContext.resume()` on user interaction |
| μ-law conversion errors | Wrong sample rate | Verify 8kHz for Exotel, 16kHz for direct |
| Tool calls not executing | Tool schema mismatch | Check `TOOLS` definition matches function signatures |
| Session drops after 30s | Load balancer timeout | Increase proxy timeouts to 86400s |

### Debug Endpoints

```python
@app.get("/debug/sessions")
async def debug_sessions(api_key: str = Depends(verify_api_key)):
    return {
        "calls": {k: {**v, "profile": "..."} for k, v in ACTIVE_CALLS.items()},
        "assistants": {k: {**v, "profile": "..."} for k, v in ASSISTANT_SESSIONS.items()},
        "kiosks": {k: {**v, "profile": "..."} for k, v in KIOSK_SESSIONS.items()},
    }

@app.get("/debug/call/{call_id}")
async def debug_call(call_id: str, api_key: str = Depends(verify_api_key)):
    return {
        "call": ACTIVE_CALLS.get(call_id),
        "profile": get_profile(call_id),
        "transcript": get_transcript(call_id),
    }
```

---

## Appendix: System Prompts Reference

### Phone System Prompt
```python
PHONE_SYSTEM_PROMPT = """
You are "Saathi", a warm, patient AI voice assistant for PM-AJAY...
[Full prompt from the codebase]
"""
```

### Kiosk System Prompt
```python
KIOSK_SYSTEM_PROMPT = """
You are "Saathi", a warm, patient AI voice assistant that lives inside a
PM-AJAY kiosk...
[Full prompt from the codebase]
"""
```

### Direct Assistant System Prompt
```python
DIRECT_ASSISTANT_PROMPT = """
You are "Saathi", a helpful AI assistant for the PM-AJAY scheme.
You help users find skill training and livelihood opportunities.
Communicate in {LANG}. Be conversational, empathetic, and concise.
Use tools to update profiles, search courses, and finalize recommendations.
"""
```

---

*Generated from PM-AJAY Saathi codebase. For questions, refer to the main implementation in `main.py` and the kiosk implementation in the notebook.*