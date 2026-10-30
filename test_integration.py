"""
test_integration.py
===================

Integration test script for the PM-AJAY Saathi backend.

Covers:
  * Call API      (operator side)  - POST /api/call, status, transcript, profile, end
  * Assistant API (mobile/web)     - REST sessions + WS /ws/assistant real-time voice

Prerequisites
-------------
pip install requests websockets

Set environment variables before running:
  SAATHI_BASE_URL   e.g. https://your-backend  (default: http://localhost:8000)
  OPERATOR_API_KEY  required for Call API endpoints
  TEST_PHONE_NUMBER e.g. +919876543210
  TEST_BENEFICIARY_ID e.g. BEN-TEST-001

Run:
  python test_integration.py
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from typing import Any

import requests
import websockets

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
BASE_URL = os.getenv("SAATHI_BASE_URL", "http://localhost:8000").rstrip("/")
OPERATOR_KEY = os.getenv("OPERATOR_API_KEY", "")
TEST_PHONE = os.getenv("TEST_PHONE_NUMBER", "+919999999999")
TEST_BENEFICIARY = os.getenv("TEST_BENEFICIARY_ID", "BEN-TEST-001")

HEADERS = {"Content-Type": "application/json"}
if OPERATOR_KEY:
    HEADERS["X-Operator-Key"] = OPERATOR_KEY

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))


def assert_response(resp: requests.Response, expected: int = 200) -> dict[str, Any]:
    try:
        data = resp.json()
    except Exception:
        data = {"raw": resp.text}
    if resp.status_code != expected:
        raise AssertionError(
            f"expected {expected}, got {resp.status_code}: {data}"
        )
    return data


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def health_check() -> None:
    try:
        r = requests.get(f"{BASE_URL}/healthz", timeout=10)
        data = r.json()
        ok = r.status_code == 200 and data.get("status") == "ok"
        record(
            "health check",
            ok,
            f"mongodb={data.get('mongodb_configured')} gemini={data.get('gemini_configured')}",
        )
    except Exception as exc:
        record("health check", False, str(exc))


# --------------------------------------------------------------------------- #
# Call API tests (operator)
# --------------------------------------------------------------------------- #
def test_call_api() -> None:
    if not OPERATOR_KEY:
        record("call api suite", False, "OPERATOR_API_KEY not set; skipping")
        return

    call_id: str | None = None

    # 1. Start call
    try:
        r = requests.post(
            f"{BASE_URL}/api/call",
            headers=HEADERS,
            json={
                "phone_number": TEST_PHONE,
                "beneficiary_id": TEST_BENEFICIARY,
                "profile": {},
                "intake_form": {},
                "prior_context": {},
            },
            timeout=30,
        )
        data = r.json()
        if r.status_code == 200 and data.get("status") == "ok":
            call_id = data.get("call_id")
            record("call api: start call", True, f"call_id={call_id}")
        else:
            record(
                "call api: start call",
                False,
                f"status={r.status_code} body={data}",
            )
            return
    except Exception as exc:
        record("call api: start call", False, str(exc))
        return

    if not call_id:
        return

    # 2. Current call status (poll a few times)
    status_ok = False
    for attempt in range(5):
        try:
            r = requests.get(
                f"{BASE_URL}/api/current_call",
                headers={"X-Operator-Key": OPERATOR_KEY},
                timeout=10,
            )
            data = r.json()
            if r.status_code == 200 and data.get("call_id") == call_id:
                status_ok = True
                record("call api: current call", True, f"status={data.get('status')}")
                break
        except Exception as exc:
            record("call api: current call", False, str(exc))
            break
        time.sleep(1)
    if not status_ok and call_id:
        record("call api: current call", False, "call id not found after polling")

    # 3. Transcript
    try:
        r = requests.get(
            f"{BASE_URL}/api/transcript/{call_id}?since=0",
            headers={"X-Operator-Key": OPERATOR_KEY},
            timeout=10,
        )
        data = r.json()
        ok = r.status_code == 200 and "chunks" in data
        record(
            "call api: transcript",
            ok,
            f"chunks={len(data.get('chunks', []))}",
        )
    except Exception as exc:
        record("call api: transcript", False, str(exc))

    # 4. Profile
    try:
        r = requests.get(
            f"{BASE_URL}/api/profile/{call_id}",
            headers={"X-Operator-Key": OPERATOR_KEY},
            timeout=10,
        )
        data = r.json()
        ok = r.status_code == 200 and "profile" in data
        record("call api: profile", ok, f"session_status={data.get('session_status')}")
    except Exception as exc:
        record("call api: profile", False, str(exc))

    # 5. End call
    try:
        r = requests.post(
            f"{BASE_URL}/api/end_call/{call_id}",
            headers={"X-Operator-Key": OPERATOR_KEY},
            timeout=15,
        )
        data = r.json()
        ok = r.status_code == 200 and data.get("status") == "ok"
        record("call api: end call", ok)
    except Exception as exc:
        record("call api: end call", False, str(exc))


# --------------------------------------------------------------------------- #
# Assistant REST API tests (mobile/web)
# --------------------------------------------------------------------------- #
def test_assistant_rest() -> None:
    session_id: str | None = None

    # 1. Create session
    try:
        r = requests.post(
            f"{BASE_URL}/api/assistant/sessions",
            headers=HEADERS,
            json={
                "beneficiary_id": TEST_BENEFICIARY,
                "phone_number": TEST_PHONE,
                "profile": {},
                "intake_form": {"language": "en"},
                "prior_context": {},
            },
            timeout=30,
        )
        data = r.json()
        if r.status_code == 200 and data.get("session_id"):
            session_id = data["session_id"]
            record(
                "assistant rest: create session",
                True,
                f"session_id={session_id} message_len={len(data.get('message',''))}",
            )
        else:
            record(
                "assistant rest: create session",
                False,
                f"status={r.status_code} body={data}",
            )
            return
    except Exception as exc:
        record("assistant rest: create session", False, str(exc))
        return

    if not session_id:
        return

    # 2. Send message
    try:
        r = requests.post(
            f"{BASE_URL}/api/assistant/sessions/{session_id}/messages",
            headers=HEADERS,
            json={"session_id": session_id, "message": "I am interested in tailoring courses."},
            timeout=30,
        )
        data = r.json()
        ok = r.status_code == 200 and bool(data.get("message"))
        record(
            "assistant rest: send message",
            ok,
            f"reply_len={len(data.get('message',''))} status={data.get('conversation_status')}",
        )
    except Exception as exc:
        record("assistant rest: send message", False, str(exc))

    # 3. Update form
    try:
        r = requests.post(
            f"{BASE_URL}/api/assistant/sessions/{session_id}/form",
            headers=HEADERS,
            json={"session_id": session_id, "form": {"language": "hi"}},
            timeout=15,
        )
        data = r.json()
        ok = r.status_code == 200 and data.get("status") == "ok"
        record("assistant rest: update form", ok)
    except Exception as exc:
        record("assistant rest: update form", False, str(exc))

    # 4. Session state
    try:
        r = requests.get(
            f"{BASE_URL}/api/assistant/sessions/{session_id}",
            headers=HEADERS,
            timeout=10,
        )
        data = r.json()
        ok = r.status_code == 200 and data.get("session_id") == session_id
        record("assistant rest: session state", ok, f"status={data.get('status')}")
    except Exception as exc:
        record("assistant rest: session state", False, str(exc))

    # 5. End session
    try:
        r = requests.post(
            f"{BASE_URL}/api/assistant/sessions/{session_id}/end",
            headers=HEADERS,
            timeout=15,
        )
        data = r.json()
        ok = r.status_code == 200 and data.get("status") == "ok"
        record("assistant rest: end session", ok)
    except Exception as exc:
        record("assistant rest: end session", False, str(exc))


# --------------------------------------------------------------------------- #
# Assistant WebSocket test (mobile/web real-time voice)
# --------------------------------------------------------------------------- #
async def test_assistant_websocket() -> None:
    uri = f"{BASE_URL.replace('http', 'ws')}/ws/assistant"
    received: list[str] = []

    try:
        async with websockets.connect(uri, open_timeout=15, close_timeout=15) as ws:
            # 1. Send identity
            await ws.send(
                json.dumps(
                    {
                        "type": "identity",
                        "beneficiary_id": TEST_BENEFICIARY,
                        "phone_number": TEST_PHONE,
                        "channel": "web",
                        "profile": {},
                        "intake_form": {"language": "en"},
                        "prior_context": {},
                    }
                )
            )

            # 2. Expect ready
            ready = False
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=10)
                received.append(msg)
                data = json.loads(msg)
                if data.get("type") == "ready" and data.get("session_id"):
                    ready = True
                    record(
                        "assistant ws: ready",
                        True,
                        f"session_id={data.get('session_id')} channel={data.get('channel')}",
                    )
                else:
                    record("assistant ws: ready", False, f"unexpected {data}")
                    return
            except asyncio.TimeoutError:
                record("assistant ws: ready", False, "timeout waiting for ready")
                return

            if not ready:
                return

            # 3. Send a text message
            await ws.send(
                json.dumps(
                    {
                        "type": "message",
                        "text": "Hello Saathi, tell me about skill training options.",
                    }
                )
            )

            # 4. Collect a few messages (transcript + audio + turn_complete)
            transcript_seen = False
            audio_seen = False
            turn_complete_seen = False
            ended_seen = False

            try:
                while True:
                    msg = await asyncio.wait_for(ws.recv(), timeout=15)
                    received.append(msg)
                    data = json.loads(msg)
                    mtype = data.get("type")

                    if mtype == "transcript":
                        transcript_seen = True
                    elif mtype == "audio":
                        audio_seen = True
                    elif mtype == "turn_complete":
                        turn_complete_seen = True
                    elif mtype == "ended":
                        ended_seen = True
                        record(
                            "assistant ws: ended",
                            True,
                            f"reason={data.get('reason')}",
                        )
                        break
                    elif mtype == "error":
                        record("assistant ws: error frame", False, data.get("message"))
                        break

                    if transcript_seen and turn_complete_seen:
                        break
            except asyncio.TimeoutError:
                pass

            record(
                "assistant ws: message roundtrip",
                transcript_seen,
                f"transcript={transcript_seen} audio={audio_seen} turn_complete={turn_complete_seen}",
            )

            # 5. Send stop
            await ws.send(json.dumps({"type": "stop"}))
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=10)
                data = json.loads(msg)
                if data.get("type") == "ended":
                    record("assistant ws: stop", True, f"reason={data.get('reason')}")
                else:
                    record("assistant ws: stop", False, f"unexpected {data}")
            except asyncio.TimeoutError:
                record("assistant ws: stop", False, "timeout waiting for ended")

    except Exception as exc:
        record("assistant ws: connect", False, str(exc))


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    print("=" * 60)
    print("SAATHI Integration Test")
    print(f"Base URL : {BASE_URL}")
    print(f"Operator : {'set' if OPERATOR_KEY else 'NOT SET (call API will be skipped)'}")
    print(f"Phone    : {TEST_PHONE}")
    print(f"Beneficiary: {TEST_BENEFICIARY}")
    print("=" * 60)

    health_check()
    test_call_api()
    test_assistant_rest()
    asyncio.run(test_assistant_websocket())

    print("=" * 60)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = sum(1 for _, ok, _ in RESULTS if not ok)
    print(f"Results: {passed} passed, {failed} failed out of {len(RESULTS)}")
    for name, ok, detail in RESULTS:
        if not ok:
            print(f"  FAILED: {name} — {detail}")
    print("=" * 60)

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
