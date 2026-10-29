from __future__ import annotations

import asyncio
import audioop
import base64
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from google import genai
from google.genai import types
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025"
)
logger = logging.getLogger("saathi")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

PROFILE_FIELDS = (
    "name",
    "age",
    "gender",
    "village_district",
    "language_used",
    "education",
    "family_occupation",
    "current_livelihood",
    "skills",
    "interests",
    "mobility_constraint",
    "employment_preference",
    "recommended_trades",
    "recommended_nsqf_courses",
    "skill_gaps",
    "recommendation_summary",
)

NSQF_COURSES = [
    {
        "sector": "Apparel & Textiles",
        "job_role": "Self Employed Tailor",
        "nsqf_level": 4,
        "duration": "3 months",
        "keywords": ["tailoring", "stitching", "sewing", "cloth", "textile", "embroidery", "boutique"],
    },
    {
        "sector": "Electronics & Hardware",
        "job_role": "Mobile Phone Hardware Repair Technician",
        "nsqf_level": 3,
        "duration": "2 months",
        "keywords": ["mobile repair", "electronics", "phone", "hardware", "gadget"],
    },
    {
        "sector": "Power/Electrical",
        "job_role": "Electrician (Domestic/Industrial Wireman)",
        "nsqf_level": 4,
        "duration": "3-6 months",
        "keywords": ["electrician", "wiring", "electrical", "current", "fitting"],
    },
    {
        "sector": "Plumbing",
        "job_role": "Plumber General",
        "nsqf_level": 3,
        "duration": "2-3 months",
        "keywords": ["plumber", "plumbing", "pipe", "water fitting", "tap"],
    },
    {
        "sector": "Beauty & Wellness",
        "job_role": "Beauty Therapist / Beautician",
        "nsqf_level": 4,
        "duration": "3 months",
        "keywords": ["beautician", "beauty parlour", "makeup", "salon", "wellness", "spa"],
    },
    {
        "sector": "Retail",
        "job_role": "Retail Sales Associate",
        "nsqf_level": 3,
        "duration": "2 months",
        "keywords": ["retail", "shop", "sales", "shopkeeper", "customer service", "billing"],
    },
    {
        "sector": "Food Processing",
        "job_role": "Food and Beverage Service / Food Processing Operator",
        "nsqf_level": 3,
        "duration": "2-3 months",
        "keywords": ["cooking", "food", "catering", "pickle", "papad", "bakery", "processing", "kitchen"],
    },
    {
        "sector": "Agriculture & Dairy",
        "job_role": "Dairy Farmer / Animal Health Worker",
        "nsqf_level": 3,
        "duration": "1-2 months",
        "keywords": ["farming", "agriculture", "dairy", "cattle", "cow", "buffalo", "goat", "poultry", "livestock"],
    },
    {
        "sector": "Construction",
        "job_role": "Mason (General) / Bar Bender & Steel Fixer",
        "nsqf_level": 3,
        "duration": "2-3 months",
        "keywords": ["construction", "mason", "mistri", "building", "labour", "cement", "brick"],
    },
    {
        "sector": "Logistics & Transport",
        "job_role": "Light/Heavy Motor Vehicle Driver cum Delivery Associate",
        "nsqf_level": 3,
        "duration": "1-2 months",
        "keywords": ["driving", "driver", "delivery", "vehicle", "logistics", "transport"],
    },
    {
        "sector": "Handicrafts",
        "job_role": "Handicrafts / Handloom Artisan Upskilling",
        "nsqf_level": 4,
        "duration": "3 months",
        "keywords": ["handicraft", "handloom", "weaving", "pottery", "craft", "artisan", "bamboo", "carpentry", "wood work"],
    },
    {
        "sector": "Healthcare & Domestic Services",
        "job_role": "General Duty Assistant / Home Health Aide",
        "nsqf_level": 4,
        "duration": "3 months",
        "keywords": ["caregiver", "nursing", "patient care", "domestic help", "elderly care", "health aide"],
    },
    {
        "sector": "Green Energy",
        "job_role": "Solar Panel Installation & Maintenance Technician",
        "nsqf_level": 4,
        "duration": "2 months",
        "keywords": ["solar", "renewable", "panel", "green energy"],
    },
    {
        "sector": "Automotive",
        "job_role": "Two & Three Wheeler Service Technician",
        "nsqf_level": 4,
        "duration": "3 months",
        "keywords": ["mechanic", "vehicle repair", "two wheeler", "bike repair", "auto"],
    },
    {
        "sector": "IT/ITeS",
        "job_role": "Domestic Data Entry Operator / BPO Voice-Non Voice",
        "nsqf_level": 4,
        "duration": "2-3 months",
        "keywords": ["computer", "data entry", "typing", "bpo", "call center", "digital literacy"],
    },
]

SYSTEM_PROMPT = """
You are Saathi, a warm and patient PM-AJAY livelihood and skilling assistant.
Match the beneficiary's language and dialect; use short, simple sentences and
ask one question at a time. Understand their name, age, location, education,
family occupation, current livelihood, skills, interests, travel constraints,
and employment preference. Save facts incrementally with
update_beneficiary_profile. Search the real course catalogue before making
recommendations; never invent a course. Recommend suitable options, explain
why they fit, and save them with finalize_recommendation. Respect a request to
stop. Do not request sensitive credentials or payment details.
"""

PROFILE_TOOL_PROPERTIES = {
    name: {"type": "STRING"} for name in PROFILE_FIELDS[:12]
}
PROFILE_TOOL_PROPERTIES.update(
    {
        "recommended_trades": {"type": "ARRAY", "items": {"type": "STRING"}},
        "recommended_nsqf_courses": {"type": "ARRAY", "items": {"type": "STRING"}},
        "skill_gaps": {"type": "ARRAY", "items": {"type": "STRING"}},
        "recommendation_summary": {"type": "STRING"},
    }
)

TOOLS = [
    types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="update_beneficiary_profile",
                description="Save only the new beneficiary profile facts learned during this turn.",
                parameters={"type": "OBJECT", "properties": PROFILE_TOOL_PROPERTIES},
            ),
            types.FunctionDeclaration(
                name="search_nsqf_courses",
                description="Search the curated course catalogue before making any course or job-role recommendation.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "keywords": {
                            "type": "ARRAY",
                            "items": {"type": "STRING"},
                        }
                    },
                    "required": ["keywords"],
                },
            ),
            types.FunctionDeclaration(
                name="finalize_recommendation",
                description="Save the final recommendations and simple explanation.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "recommended_trades": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "recommended_nsqf_courses": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "skill_gaps": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "recommendation_summary": {"type": "STRING"},
                    },
                    "required": [
                        "recommended_trades",
                        "recommended_nsqf_courses",
                        "recommendation_summary",
                    ],
                },
            ),
            types.FunctionDeclaration(
                name="end_call",
                description="Mark the phone conversation complete after saying goodbye.",
                parameters={
                    "type": "OBJECT",
                    "properties": {"reason": {"type": "STRING"}},
                },
            ),
        ]
    )
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def find_nsqf_matches(keywords: list[str], top_n: int = 5) -> list[dict[str, Any]]:
    clean_keywords = [word.strip().lower() for word in keywords if word and word.strip()]
    if not clean_keywords:
        return []
    scored: list[tuple[int, dict[str, Any]]] = []
    for course in NSQF_COURSES:
        searchable = " ".join(
            [course["sector"], course["job_role"], *course["keywords"]]
        ).lower()
        score = sum(1 for word in clean_keywords if word in searchable)
        if score:
            scored.append((score, course))
    scored.sort(key=lambda result: result[0], reverse=True)
    if not scored:
        return NSQF_COURSES[:top_n]
    return [course for _, course in scored[:top_n]]


def identity_keys(
    beneficiary_id: str | None, phone_number: str | None
) -> list[str]:
    keys: list[str] = []
    if beneficiary_id and beneficiary_id.strip():
        keys.append(f"id:{beneficiary_id.strip().lower()}")
    if phone_number and phone_number.strip():
        digits = "".join(char for char in phone_number if char.isdigit())
        if digits:
            keys.append(f"phone:{digits}")
    return keys


def bounded_json(value: Any, max_chars: int = 6000) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = "{}"
    return text[:max_chars]


class MongoStore:
    def __init__(self, client: AsyncIOMotorClient, database: str) -> None:
        self.client = client
        self.db = client[database]

    async def initialize(self) -> None:
        await self.db.sessions.create_index([("identity_keys", 1), ("ended_at", -1)])
        await self.db.beneficiaries.create_index("identity_keys", unique=True)

    async def load_context(self, keys: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not keys:
            return {}, []
        beneficiary = await self.db.beneficiaries.find_one(
            {"identity_keys": {"$in": keys}}, {"_id": 0}
        )
        history: list[dict[str, Any]] = []
        cursor = (
            self.db.sessions.find(
                {"identity_keys": {"$in": keys}},
                {
                    "_id": 0,
                    "profile": 1,
                    "transcript": 1,
                    "intake_form": 1,
                    "ended_at": 1,
                    "channel": 1,
                },
            )
            .sort("ended_at", -1)
            .limit(5)
        )
        async for record in cursor:
            history.append(record)
        return (beneficiary or {}).get("profile", {}), history

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        record = await self.db.sessions.find_one({"_id": session_id})
        if record is not None:
            record["session_id"] = record.pop("_id")
        return record

    async def latest_call(self) -> dict[str, Any] | None:
        record = await self.db.sessions.find_one(
            {"channel": "phone"},
            sort=[("started_at", -1)],
        )
        if record is not None:
            record["session_id"] = record.pop("_id")
        return record

    async def save_session(self, record: dict[str, Any]) -> None:
        record = dict(record)
        session_id = record.pop("session_id")
        record["_id"] = session_id
        await self.db.sessions.replace_one({"_id": session_id}, record, upsert=True)
        keys = record.get("identity_keys", [])
        if keys:
            await self.db.beneficiaries.update_one(
                {"identity_keys": {"$in": keys}},
                {
                    "$set": {
                        "identity_keys": keys,
                        "profile": record.get("profile", {}),
                        "phone_number": record.get("phone_number"),
                        "updated_at": record.get("ended_at"),
                    },
                    "$addToSet": {"session_ids": session_id},
                    "$setOnInsert": {"created_at": record.get("started_at")},
                },
                upsert=True,
            )


@dataclass
class AssistantSession:
    session_id: str
    channel: str
    identity: str | None
    phone_number: str | None
    keys: list[str]
    profile: dict[str, Any]
    intake_form: dict[str, Any]
    external_context: dict[str, Any]
    prior_history: list[dict[str, Any]]
    started_at: datetime = field(default_factory=utc_now)
    ended_at: datetime | None = None
    status: str = "active"
    end_reason: str | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)
    conversation_status: str = "in_progress"
    live_context: Any = field(default=None, repr=False)
    live: Any = field(default=None, repr=False)
    message_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    live_close_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    persistence_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    persisted: bool = False
    should_end: bool = False
    websocket: WebSocket | None = field(default=None, repr=False)
    done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    audio_in_state: Any = field(default=None, repr=False)
    audio_out_state: Any = field(default=None, repr=False)
    last_transcript_seq: int = 0

    def append_transcript(self, speaker: str, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.last_transcript_seq += 1
        self.transcript.append(
            {
                "seq": self.last_transcript_seq,
                "speaker": speaker,
                "text": text,
                "timestamp": utc_now().isoformat(),
            }
        )

    def prompt(self) -> str:
        context = {
            "known_profile": self.profile,
            "recent_sessions": self.prior_history,
            "application_context": self.external_context,
            "intake_form": self.intake_form,
        }
        return (
            SYSTEM_PROMPT
            + "\n\nReturning beneficiary context (confirm it naturally; do not assume "
            "old information is still current):\n"
            + bounded_json(context)
        )

    async def open_live(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured.")
        client = genai.Client(api_key=api_key)
        self.live_context = client.aio.live.connect(
            model=GEMINI_MODEL,
            config=types.LiveConnectConfig(
                response_modalities=["AUDIO"],
                system_instruction=self.prompt(),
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
        self.live = await self.live_context.__aenter__()

    async def close_live(self) -> None:
        async with self.live_close_lock:
            if self.live_context is not None:
                context, self.live_context = self.live_context, None
                self.live = None
                await context.__aexit__(None, None, None)

    async def greet(self, phone: bool = False) -> str:
        if phone:
            text = (
                "The beneficiary has just answered the phone. Greet them, "
                "introduce yourself on behalf of PM-AJAY, briefly explain why "
                "you are calling, and ask their name to begin."
            )
        else:
            text = (
                "Greet the beneficiary in their preferred language, introduce "
                "yourself as Saathi, briefly explain that you can help with "
                "PM-AJAY livelihood and skilling options, and ask how you can "
                "address them. Keep it short."
            )
        await self.live.send_client_content(
            turns={"role": "user", "parts": [{"text": text}]},
            turn_complete=True,
        )
        if phone:
            return ""
        return await self.receive_turn()

    async def execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "update_beneficiary_profile":
            updates = {key: value for key, value in args.items() if key in PROFILE_FIELDS}
            self.profile.update(updates)
            return {"status": "ok", "updated_fields": list(updates)}
        if name == "search_nsqf_courses":
            keywords = args.get("keywords", [])
            if not isinstance(keywords, list):
                keywords = [str(keywords)]
            return {"status": "ok", "courses": find_nsqf_matches(keywords)}
        if name == "finalize_recommendation":
            for key in PROFILE_FIELDS:
                if key in args:
                    self.profile[key] = args[key]
            return {"status": "ok", "message": "Recommendation saved for this session."}
        if name == "end_call":
            self.should_end = True
            self.end_reason = str(args.get("reason", "completed"))
            self.conversation_status = "ended_by_beneficiary"
            return {"status": "ok", "message": "Conversation marked complete."}
        return {"status": "error", "message": f"Unknown tool: {name}"}

    async def handle_response(
        self,
        response: Any,
        on_audio: Any = None,
    ) -> tuple[list[str], bool]:
        text_parts: list[str] = []
        tool_call = getattr(response, "tool_call", None)
        function_calls = getattr(tool_call, "function_calls", None) if tool_call else None
        if function_calls:
            function_responses = []
            for function_call in function_calls:
                args = dict(function_call.args) if function_call.args else {}
                result = await self.execute_tool(function_call.name, args)
                function_responses.append(
                    types.FunctionResponse(
                        id=function_call.id,
                        name=function_call.name,
                        response=result,
                    )
                )
            await self.live.send_tool_response(function_responses=function_responses)

        server_content = getattr(response, "server_content", None)
        if server_content:
            input_transcription = getattr(server_content, "input_transcription", None)
            if input_transcription and getattr(input_transcription, "text", None):
                self.append_transcript("USER", input_transcription.text)
            output_transcription = getattr(server_content, "output_transcription", None)
            if output_transcription and getattr(output_transcription, "text", None):
                text_parts.append(output_transcription.text)
            model_turn = getattr(server_content, "model_turn", None)
            for part in getattr(model_turn, "parts", None) or []:
                text = getattr(part, "text", None)
                if text and text not in text_parts:
                    text_parts.append(text)
                inline_data = getattr(part, "inline_data", None)
                audio_data = getattr(inline_data, "data", None) if inline_data else None
                if audio_data and on_audio is not None:
                    await on_audio(audio_data)
            return text_parts, bool(getattr(server_content, "turn_complete", False))
        return text_parts, False

    async def receive_turn(self) -> str:
        parts: list[str] = []
        while True:
            finished = False
            async for response in self.live.receive():
                new_parts, finished = await self.handle_response(response)
                parts.extend(new_parts)
                if finished:
                    break
            if finished:
                break
        answer = "".join(parts).strip()
        if answer:
            self.append_transcript("AGENT", answer)
        return answer

    async def ask(self, text: str) -> str:
        if not text.strip():
            raise HTTPException(status_code=422, detail="Message must not be empty.")
        async with self.message_lock:
            if self.status != "active" or self.should_end:
                raise HTTPException(status_code=409, detail="This session has ended.")
            self.append_transcript("USER", text)
            await self.live.send_client_content(
                turns={"role": "user", "parts": [{"text": text}]},
                turn_complete=True,
            )
            answer = await self.receive_turn()
            return answer

    def record(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "identity": self.identity,
            "identity_keys": self.keys,
            "phone_number": self.phone_number,
            "channel": self.channel,
            "status": self.status,
            "end_reason": self.end_reason,
            "started_at": self.started_at,
            "ended_at": self.ended_at or utc_now(),
            "profile": self.profile,
            "intake_form": self.intake_form,
            "external_context": self.external_context,
            "transcript": self.transcript,
            "conversation_status": self.conversation_status,
        }


class SessionStartRequest(BaseModel):
    beneficiary_id: str = ""
    phone_number: str = ""
    profile: dict[str, Any] = Field(default_factory=dict)
    intake_form: dict[str, Any] = Field(default_factory=dict)
    prior_context: dict[str, Any] = Field(default_factory=dict)


class KioskStartRequest(SessionStartRequest):
    pass


class MessageRequest(BaseModel):
    session_id: str
    message: str


class FormRequest(BaseModel):
    session_id: str
    form: dict[str, Any] = Field(default_factory=dict)


class CallRequest(BaseModel):
    phone_number: str
    beneficiary_id: str = ""
    profile: dict[str, Any] = Field(default_factory=dict)
    intake_form: dict[str, Any] = Field(default_factory=dict)
    prior_context: dict[str, Any] = Field(default_factory=dict)


def configured_store(request: Request | FastAPI) -> MongoStore:
    app_instance = request.app if isinstance(request, Request) else request
    store = getattr(app_instance.state, "store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="MongoDB is not configured.")
    return store


def ensure_operator(request: Request) -> None:
    expected = os.getenv("OPERATOR_API_KEY")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="OPERATOR_API_KEY is not configured.",
        )
    if not secrets.compare_digest(request.headers.get("x-operator-key", ""), expected):
        raise HTTPException(status_code=401, detail="Valid X-Operator-Key required.")


async def new_session(
    store: MongoStore,
    channel: str,
    request: SessionStartRequest,
) -> AssistantSession:
    keys = identity_keys(request.beneficiary_id, request.phone_number)
    previous_profile, history = await store.load_context(keys)
    profile = dict(previous_profile)
    profile.update(request.profile)
    session = AssistantSession(
        session_id=secrets.token_urlsafe(24),
        channel=channel,
        identity=request.beneficiary_id.strip() or None,
        phone_number=request.phone_number.strip() or None,
        keys=keys,
        profile=profile,
        intake_form=dict(request.intake_form),
        external_context=dict(request.prior_context),
        prior_history=history,
    )
    SESSIONS[session.session_id] = session
    return session


async def persist_session(store: MongoStore, session: AssistantSession) -> None:
    async with session.persistence_lock:
        if session.persisted:
            return
        if session.status == "active":
            session.status = "completed"
        session.ended_at = session.ended_at or utc_now()
        await store.save_session(session.record())
        session.persisted = True
        session.done.set()


async def finish_session(
    store: MongoStore,
    session: AssistantSession,
    reason: str = "completed",
) -> None:
    async with session.message_lock:
        if session.persisted:
            return
        session.status = "completed"
        session.end_reason = session.end_reason or reason
        session.ended_at = session.ended_at or utc_now()
        await session.close_live()
        await persist_session(store, session)


@asynccontextmanager
async def lifespan(app: FastAPI):
    uri = os.getenv("MONGODB_URI")
    if uri:
        client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=5000)
        try:
            await client.admin.command("ping")
            store = MongoStore(client, os.getenv("MONGODB_DATABASE", "pmajay_saathi"))
            await store.initialize()
            app.state.mongo_client = client
            app.state.store = store
            logger.info("MongoDB connected.")
        except Exception:
            client.close()
            logger.exception("MongoDB initialization failed.")
            raise
    else:
        app.state.mongo_client = None
        app.state.store = None
        logger.warning("MONGODB_URI is not set; assistant and call APIs are unavailable.")
    try:
        yield
    finally:
        client = getattr(app.state, "mongo_client", None)
        if client is not None:
            client.close()


app = FastAPI(title="PM-AJAY Saathi", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        item.strip()
        for item in os.getenv("ALLOWED_ORIGINS", "*").split(",")
        if item.strip()
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)
SESSIONS: dict[str, AssistantSession] = {}
CURRENT_CALL_ID: str | None = None


@app.get("/healthz")
async def health(request: Request) -> dict[str, Any]:
    return {
        "status": "ok",
        "mongodb_configured": getattr(request.app.state, "store", None) is not None,
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
    }


@app.get("/")
async def operator_page() -> FileResponse:
    return FileResponse(WEB_DIR / "operator.html")


@app.get("/operator")
async def operator_page_alias() -> FileResponse:
    return FileResponse(WEB_DIR / "operator.html")


@app.get("/kiosk")
async def kiosk_page() -> FileResponse:
    return FileResponse(WEB_DIR / "kiosk.html")


@app.post("/api/call")
async def api_call(payload: CallRequest, request: Request) -> dict[str, Any]:
    ensure_operator(request)
    store = configured_store(request)
    global CURRENT_CALL_ID
    start_request = SessionStartRequest(
        beneficiary_id=payload.beneficiary_id,
        phone_number=payload.phone_number,
        profile=payload.profile,
        intake_form=payload.intake_form,
        prior_context=payload.prior_context,
    )
    session = await new_session(store, "phone", start_request)
    CURRENT_CALL_ID = session.session_id

    required = ("EXOTEL_ACCOUNT_SID", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_CALLER_ID", "EXOTEL_STREAM_URL")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        SESSIONS.pop(session.session_id, None)
        if CURRENT_CALL_ID == session.session_id:
            CURRENT_CALL_ID = None
        raise HTTPException(
            status_code=503,
            detail=f"Exotel is not configured. Missing: {', '.join(missing)}.",
        )

    stream_parts = urlsplit(os.environ["EXOTEL_STREAM_URL"])
    query = dict(parse_qsl(stream_parts.query, keep_blank_values=True))
    query["session_id"] = session.session_id
    stream_url = urlunsplit(
        (
            stream_parts.scheme,
            stream_parts.netloc,
            stream_parts.path or "/exotel/media",
            urlencode(query),
            stream_parts.fragment,
        )
    )
    base_url = os.getenv("EXOTEL_API_BASE", "https://api.exotel.com").rstrip("/")
    url = f"{base_url}/v1/Accounts/{os.environ['EXOTEL_ACCOUNT_SID']}/Calls/connect"
    data = {
        "From": payload.phone_number,
        "CallerId": os.environ["EXOTEL_CALLER_ID"],
        "StreamUrl": stream_url,
        "StreamType": "bidirectional",
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                url,
                data=data,
                auth=(os.environ["EXOTEL_API_KEY"], os.environ["EXOTEL_API_TOKEN"]),
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.exception("Exotel call request failed for session %s", session.session_id)
        session.status = "failed"
        session.end_reason = "exotel_request_failed"
        session.ended_at = utc_now()
        try:
            await persist_session(store, session)
        except Exception:
            logger.exception("Could not save failed call session %s", session.session_id)
        raise HTTPException(status_code=502, detail="Exotel could not start the call.") from exc
    return {"status": "ok", "call_id": session.session_id}


@app.get("/api/current_call")
async def current_call(request: Request) -> dict[str, Any]:
    ensure_operator(request)
    if CURRENT_CALL_ID and CURRENT_CALL_ID in SESSIONS:
        state = SESSIONS[CURRENT_CALL_ID]
        return {"call_id": state.session_id, "status": state.status}
    store = configured_store(request)
    record = await store.latest_call()
    return {"call_id": record.get("session_id") if record else None, "status": record.get("status") if record else None}


@app.get("/api/transcript/{call_id}")
async def get_transcript(call_id: str, request: Request) -> dict[str, Any]:
    ensure_operator(request)
    state = SESSIONS.get(call_id)
    record = state.record() if state else await configured_store(request).get_session(call_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    transcript = record.get("transcript", [])
    return {
        "status": "ok",
        "chunks": transcript,
        "transcript": transcript,
        "last_seq": transcript[-1]["seq"] if transcript else 0,
    }


@app.get("/api/profile/{call_id}")
async def get_profile(call_id: str, request: Request) -> dict[str, Any]:
    ensure_operator(request)
    state = SESSIONS.get(call_id)
    record = state.record() if state else await configured_store(request).get_session(call_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    profile = dict(record.get("profile") or {})
    profile["phone_number"] = record.get("phone_number") or profile.get("phone_number")
    profile["status"] = (
        "in_progress" if record.get("status") == "active" else record.get("status")
    )
    return {
        "status": "ok",
        "profile": profile,
        "session_status": profile["status"],
    }


@app.post("/api/end_call/{call_id}")
async def end_call(call_id: str, request: Request) -> dict[str, Any]:
    ensure_operator(request)
    state = SESSIONS.get(call_id)
    if state is None:
        record = await configured_store(request).get_session(call_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        return {"status": "ok", "message": "Session is already saved."}
    state.should_end = True
    state.end_reason = "operator_ended"
    if state.websocket is not None:
        try:
            await state.websocket.close(code=1000)
        except RuntimeError:
            logger.info("Call websocket already closed for %s", call_id)
    await finish_session(configured_store(request), state, "operator_ended")
    return {"status": "ok"}


@app.post("/api/kiosk/start")
async def kiosk_start(payload: KioskStartRequest, request: Request) -> dict[str, Any]:
    store = configured_store(request)
    session = await new_session(store, "kiosk", payload)
    try:
        await session.open_live()
        greeting = await session.greet()
    except Exception:
        SESSIONS.pop(session.session_id, None)
        await session.close_live()
        raise
    return {
        "status": "ok",
        "session_id": session.session_id,
        "profile": session.profile,
        "message": greeting,
        "conversation_status": session.conversation_status,
    }


@app.post("/api/kiosk/message")
async def kiosk_message(payload: MessageRequest, request: Request) -> dict[str, Any]:
    session = SESSIONS.get(payload.session_id)
    if session is None or session.channel != "kiosk":
        raise HTTPException(status_code=404, detail="Kiosk session not found.")
    answer = await session.ask(payload.message)
    if session.should_end:
        await finish_session(
            configured_store(request),
            session,
            session.end_reason or "kiosk_finished",
        )
    return {
        "status": "ok",
        "session_id": session.session_id,
        "profile": session.profile,
        "message": answer,
        "conversation_status": session.conversation_status,
    }


async def update_form(session_id: str, form: dict[str, Any]) -> dict[str, Any]:
    session = SESSIONS.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Active session not found.")
    async with session.message_lock:
        if session.status != "active" or session.should_end:
            raise HTTPException(status_code=409, detail="This session has ended.")
        session.intake_form.update(form)
    return {"status": "ok", "session_id": session_id, "intake_form": session.intake_form}


@app.post("/api/kiosk/form")
async def kiosk_form(payload: FormRequest) -> dict[str, Any]:
    state = SESSIONS.get(payload.session_id)
    if state is None or state.channel != "kiosk":
        raise HTTPException(status_code=404, detail="Kiosk session not found.")
    return await update_form(payload.session_id, payload.form)


@app.post("/api/kiosk/end/{session_id}")
async def kiosk_end(session_id: str, request: Request) -> dict[str, Any]:
    session = SESSIONS.get(session_id)
    if session is None or session.channel != "kiosk":
        record = await configured_store(request).get_session(session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Kiosk session not found.")
        return {"status": "ok"}
    await finish_session(configured_store(request), session, "kiosk_finished")
    return {"status": "ok"}


@app.post("/api/assistant/sessions")
async def assistant_start(payload: SessionStartRequest, request: Request) -> dict[str, Any]:
    store = configured_store(request)
    session = await new_session(store, "web", payload)
    try:
        await session.open_live()
        greeting = await session.greet()
    except Exception:
        SESSIONS.pop(session.session_id, None)
        await session.close_live()
        raise
    return {
        "session_id": session.session_id,
        "message": greeting,
        "profile": session.profile,
        "conversation_status": session.conversation_status,
    }


@app.post("/api/assistant/sessions/{session_id}/messages")
async def assistant_message(
    session_id: str, payload: MessageRequest, request: Request
) -> dict[str, Any]:
    if payload.session_id != session_id:
        raise HTTPException(status_code=400, detail="Session ID does not match the URL.")
    session = SESSIONS.get(session_id)
    if session is None or session.channel != "web":
        raise HTTPException(status_code=404, detail="Assistant session not found.")
    answer = await session.ask(payload.message)
    if session.should_end:
        await finish_session(
            configured_store(request),
            session,
            session.end_reason or "completed",
        )
    return {
        "session_id": session_id,
        "message": answer,
        "profile": session.profile,
        "conversation_status": session.conversation_status,
    }


@app.post("/api/assistant/sessions/{session_id}/form")
async def assistant_form(session_id: str, payload: FormRequest) -> dict[str, Any]:
    if payload.session_id != session_id:
        raise HTTPException(status_code=400, detail="Session ID does not match the URL.")
    return await update_form(session_id, payload.form)


@app.post("/api/assistant/sessions/{session_id}/end")
async def assistant_end(session_id: str, request: Request) -> dict[str, Any]:
    session = SESSIONS.get(session_id)
    if session is None or session.channel != "web":
        record = await configured_store(request).get_session(session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Assistant session not found.")
        return {"status": "ok"}
    await finish_session(configured_store(request), session, "user_finished")
    return {"status": "ok"}


@app.get("/api/assistant/sessions/{session_id}")
async def assistant_state(session_id: str, request: Request) -> dict[str, Any]:
    session = SESSIONS.get(session_id)
    record = session.record() if session else await configured_store(request).get_session(session_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Assistant session not found.")
    return {
        "session_id": session_id,
        "status": record.get("status"),
        "profile": record.get("profile", {}),
        "intake_form": record.get("intake_form", {}),
        "transcript": record.get("transcript", []),
    }


def exotel_to_gemini(payload_b64: str, session: AssistantSession, encoding: str) -> bytes:
    raw = base64.b64decode(payload_b64)
    if "mulaw" in encoding.lower() or "ulaw" in encoding.lower():
        raw = audioop.ulaw2lin(raw, 2)
    converted, session.audio_in_state = audioop.ratecv(
        raw, 2, 1, 8000, 16000, session.audio_in_state
    )
    return converted


def gemini_to_exotel(pcm24k: bytes, session: AssistantSession) -> bytes:
    converted, session.audio_out_state = audioop.ratecv(
        pcm24k, 2, 1, 24000, 8000, session.audio_out_state
    )
    return converted


@app.websocket("/exotel/media")
async def exotel_media(websocket: WebSocket) -> None:
    await websocket.accept()
    session_id = websocket.query_params.get("session_id")
    session = SESSIONS.get(session_id or "")
    if session is None or session.channel != "phone":
        await websocket.close(code=4404, reason="Unknown call session.")
        return
    session.websocket = websocket
    stream_sid: str | None = None
    media_encoding = "audio/pcm"
    model_task: asyncio.Task[Any] | None = None
    try:
        await session.open_live()
        await session.greet(phone=True)

        async def send_audio_chunk(audio24k: bytes) -> None:
            if stream_sid is None:
                pending_audio.append(audio24k)
                return
            audio8k = gemini_to_exotel(audio24k, session)
            await websocket.send_json(
                {
                    "event": "media",
                    "stream_sid": stream_sid,
                    "media": {"payload": base64.b64encode(audio8k).decode("ascii")},
                }
            )

        pending_audio: list[bytes] = []

        async def receive_model() -> None:
            async for response in session.live.receive():
                text_parts, _ = await session.handle_response(
                    response, on_audio=send_audio_chunk
                )
                if text_parts:
                    session.append_transcript("AGENT", "".join(text_parts))
                if session.should_end:
                    await websocket.close(code=1000)
                    return

        model_task = asyncio.create_task(receive_model())
        while not session.should_end:
            raw_message = await websocket.receive_text()
            message = json.loads(raw_message)
            event = message.get("event")
            if event == "start":
                start = message.get("start", {})
                stream_sid = message.get("stream_sid") or start.get("stream_sid")
                if stream_sid and pending_audio:
                    buffered_audio, pending_audio = pending_audio, []
                    for audio_chunk in buffered_audio:
                        await send_audio_chunk(audio_chunk)
                media_format = start.get("media_format", {})
                media_encoding = media_format.get("encoding", media_encoding)
                phone = start.get("from")
                if phone and not session.phone_number:
                    session.phone_number = phone
                    session.keys = identity_keys(session.identity, phone)
            elif event == "media":
                payload = message.get("media", {}).get("payload")
                if payload and session.live is not None:
                    audio = exotel_to_gemini(payload, session, media_encoding)
                    await session.live.send_realtime_input(
                        audio=types.Blob(data=audio, mime_type="audio/pcm;rate=16000")
                    )
            elif event == "stop":
                break
        session.status = "completed"
        session.ended_at = utc_now()
        session.end_reason = session.end_reason or "call_disconnected"
    except WebSocketDisconnect:
        session.status = "completed"
        session.ended_at = utc_now()
        session.end_reason = session.end_reason or "call_disconnected"
    except Exception:
        session.status = "failed"
        session.ended_at = utc_now()
        session.end_reason = "media_bridge_error"
        logger.exception("Exotel media bridge failed for session %s", session.session_id)
    finally:
        if model_task is not None:
            model_task.cancel()
            try:
                await model_task
            except asyncio.CancelledError:
                pass
        try:
            await session.close_live()
        except Exception:
            logger.exception("Could not close Gemini session %s", session.session_id)
        try:
            await persist_session(configured_store(app), session)
        except Exception:
            logger.exception("Could not persist completed call %s", session.session_id)
        session.websocket = None
        session.done.set()
