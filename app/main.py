import os, uuid, logging
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import Optional
import httpx
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import String, DateTime, JSON, select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from google import genai

logging.basicConfig(level=logging.INFO)
log=logging.getLogger('saathi')
DATABASE_URL=os.getenv('DATABASE_URL','').replace('postgres://','postgresql+asyncpg://').replace('postgresql://','postgresql+asyncpg://')
engine=create_async_engine(DATABASE_URL,pool_pre_ping=True) if DATABASE_URL else None
DB=async_sessionmaker(engine,expire_on_commit=False) if engine else None
class Base(DeclarativeBase): pass
class Conversation(Base):
    __tablename__='conversations'
    session_id: Mapped[str]=mapped_column(String(80),primary_key=True)
    channel: Mapped[str]=mapped_column(String(24),default='web')
    beneficiary_id: Mapped[Optional[str]]=mapped_column(String(160),nullable=True,index=True)
    phone_number: Mapped[Optional[str]]=mapped_column(String(40),nullable=True,index=True)
    status: Mapped[str]=mapped_column(String(32),default='active')
    started_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
    ended_at: Mapped[Optional[datetime]]=mapped_column(DateTime(timezone=True),nullable=True)
    profile: Mapped[dict]=mapped_column(JSON,default=dict)
    messages: Mapped[list]=mapped_column(JSON,default=list)
    app_context: Mapped[dict]=mapped_column(JSON,default=dict)

@asynccontextmanager
async def lifespan(app):
    if engine:
        async with engine.begin() as c: await c.run_sync(Base.metadata.create_all)
    yield
app=FastAPI(title='Saathi PM-AJAY API',version='1.0',lifespan=lifespan)
# Hot session state: no database write for each turn. One instance only; see README.
STATES={}
SYSTEM='''You are Saathi, a respectful PM-AJAY livelihood mapping assistant. Ask one question at a time and conduct an empathetic interview covering name, age, location, language, education, family occupation, current livelihood, skills/interests, mobility and employment preference. Use prior profile and conversation history; do not repeat answered questions. Treat app context as potentially stale and confirm it. Give grounded skilling/livelihood suggestions; never claim a benefit, job, payment, admission or seat is approved. Ask consent before collecting personal data. Keep kiosk responses short in simple Hindi unless the user chooses another language.'''
COURSES=[{'sector':'Apparel & Textiles','job_role':'Self Employed Tailor','level':4,'duration':'3 months','keywords':['tailoring','stitching','sewing']},{'sector':'Electronics','job_role':'Mobile Phone Hardware Repair Technician','level':3,'duration':'2 months','keywords':['mobile','electronics','repair']},{'sector':'Power/Electrical','job_role':'Electrician','level':4,'duration':'3-6 months','keywords':['electrician','wiring']},{'sector':'Plumbing','job_role':'Plumber General','level':3,'duration':'2-3 months','keywords':['plumber','pipe']},{'sector':'Beauty & Wellness','job_role':'Beautician','level':4,'duration':'3 months','keywords':['beauty','salon']},{'sector':'Retail','job_role':'Retail Sales Associate','level':3,'duration':'2 months','keywords':['retail','sales','shop']},{'sector':'Agriculture & Dairy','job_role':'Dairy Farmer','level':3,'duration':'1-2 months','keywords':['farming','agriculture','dairy']},{'sector':'IT/ITeS','job_role':'Domestic Data Entry Operator','level':4,'duration':'2-3 months','keywords':['computer','data entry','typing']}]
class Start(BaseModel):
    channel: str=Field(default='web',pattern='^(web|kiosk|app)$')
    beneficiary_id: str|None=None
    phone_number: str|None=None
    app_context: dict=Field(default_factory=dict)
    consent: bool=False
class Message(BaseModel): message: str=Field(min_length=1,max_length=10000)
class Call(Start): phone_number: str=Field(min_length=6,max_length=40)
async def save(s):
    if not DB: raise HTTPException(503,'Configure DATABASE_URL to persist sessions')
    async with DB() as db:
        row=await db.get(Conversation,s['session_id'])
        if row is None:
            row=Conversation(session_id=s['session_id'],channel=s['channel'],beneficiary_id=s.get('beneficiary_id'),phone_number=s.get('phone_number'),started_at=s['started_at'])
            db.add(row)
        row.status=s['status']; row.ended_at=datetime.now(timezone.utc) if s['status']!='active' else None
        row.profile=s['profile']; row.messages=s['messages']; row.app_context=s['app_context']
        await db.commit()
async def start(data,channel=None):
    if not data.consent: raise HTTPException(400,'Consent is required before collecting beneficiary data')
    sid=str(uuid.uuid4()); s={'session_id':sid,'channel':channel or data.channel,'beneficiary_id':data.beneficiary_id,'phone_number':data.phone_number,'profile':{},'messages':[],'app_context':data.app_context,'status':'active','started_at':datetime.now(timezone.utc),'lock':False}
    ident=data.beneficiary_id or data.phone_number
    if DB and ident:
        async with DB() as db:
            q=select(Conversation).where(Conversation.beneficiary_id==ident).order_by(Conversation.started_at.desc()).limit(1)
            old=(await db.execute(q)).scalar_one_or_none()
            if old is None:
                q=select(Conversation).where(Conversation.phone_number==ident).order_by(Conversation.started_at.desc()).limit(1); old=(await db.execute(q)).scalar_one_or_none()
            if old:
                s['profile'].update(old.profile or {}); s['messages'].extend((old.messages or [])[-12:]); s['app_context']={'provided':data.app_context,'previous_session_id':old.session_id}
    STATES[sid]=s; return s
@app.get('/health')
async def health(): return {'status':'ok','database_configured':bool(DB),'gemini_configured':bool(os.getenv('GEMINI_API_KEY'))}
@app.get('/',response_class=HTMLResponse)
@app.get('/kiosk',response_class=HTMLResponse)
async def home():
    return HTMLResponse('''<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Saathi PM-AJAY</title><style>body{font:16px system-ui;max-width:760px;margin:2rem auto;padding:1rem;background:#f4f5f7}main{background:white;padding:1.5rem;border-radius:14px}input,textarea,button{font:inherit;padding:.8rem;width:100%;box-sizing:border-box;margin:.3rem 0}button{background:#14532d;color:white;border:0;border-radius:8px}.msg{padding:.7rem;border-bottom:1px solid #ddd;white-space:pre-wrap}</style><main><h1>Saathi — PM-AJAY</h1><p>Start a direct assistant session. Your prior profile may be restored using the same beneficiary ID.</p><input id="bid" placeholder="Beneficiary/app ID (optional)"><textarea id="ctx" placeholder='App context JSON (optional), e.g. {"education":"12th pass"}'></textarea><label><input id="consent" type="checkbox" style="width:auto"> I consent to this livelihood interview and data collection.</label><button onclick="start()">Start session</button><p id="status"></p><section id="chat"></section><textarea id="msg" placeholder="अपनी जानकारी यहाँ लिखें…"></textarea><button onclick="send()">Send</button><button onclick="finish()">Finish & save session</button><script>let sid;const esc=s=>s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));async function start(){let ctx={};try{ctx=JSON.parse(document.querySelector('#ctx').value||'{}')}catch(e){alert('App context must be JSON');return}let r=await fetch('/api/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({channel:location.pathname==='/kiosk'?'kiosk':'web',beneficiary_id:document.querySelector('#bid').value||null,app_context:ctx,consent:document.querySelector('#consent').checked})});let d=await r.json();if(!r.ok){alert(d.detail);return}sid=d.session_id;document.querySelector('#status').textContent='Session '+sid+(d.previous_session_loaded?' — previous history loaded':'')}async function send(){if(!sid)return alert('Start session first');let el=document.querySelector('#msg'),m=el.value.trim();if(!m)return;el.value='';let r=await fetch('/api/sessions/'+sid+'/messages',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:m})}),d=await r.json();document.querySelector('#chat').insertAdjacentHTML('beforeend','<div class="msg"><b>You:</b> '+esc(m)+'</div><div class="msg"><b>Saathi:</b> '+esc(d.reply||d.detail||'Error')+'</div>')}async function finish(){if(!sid)return;let r=await fetch('/api/sessions/'+sid+'/finish',{method:'POST'});document.querySelector('#status').textContent=r.ok?'Session saved':'Save failed'}</script></main></html>''')
@app.post('/api/sessions')
async def create_session(data:Start):
    s=await start(data); return {'session_id':s['session_id'],'previous_session_loaded':bool(s['app_context'].get('previous_session_id')),'profile':s['profile']}
@app.post('/api/kiosk/sessions')
async def kiosk(data:Start): return await create_session(data.model_copy(update={'channel':'kiosk'}))
@app.get('/api/sessions/{sid}')
async def session(sid:str):
    s=STATES.get(sid)
    if not s: raise HTTPException(404,'Session not active on this instance')
    return {k:v for k,v in s.items() if k!='lock'}
@app.post('/api/sessions/{sid}/messages')
async def message(sid:str,data:Message):
    s=STATES.get(sid)
    if not s: raise HTTPException(404,'Session not active on this instance')
    if s['lock']: raise HTTPException(409,'Another message is being processed')
    s['lock']=True
    try:
        s['messages'].append({'role':'user','text':data.message})
        if not os.getenv('GEMINI_API_KEY'): raise HTTPException(503,'GEMINI_API_KEY is not configured')
        client=genai.Client(api_key=os.environ['GEMINI_API_KEY'])
        courses=[c for c in COURSES if any(k in (data.message+' '+str(s['profile'])).lower() for k in c['keywords'])][:5]
        prompt=f'{SYSTEM}\nChannel: {s["channel"]}\nProfile: {s["profile"]}\nApp context: {s["app_context"]}\nRecent history: {s["messages"][-16:]}\nIllustrative NSQF matches: {courses}\nUser: {data.message}\nAnswer naturally. If they explicitly state profile facts, append a line PROFILE_UPDATE: followed by a JSON object.'
        result=await client.aio.models.generate_content(model=os.getenv('GEMINI_MODEL','gemini-2.5-flash'),contents=prompt)
        answer=(result.text or '').strip()
        if 'PROFILE_UPDATE:' in answer:
            import json
            answer,_,raw=answer.partition('PROFILE_UPDATE:')
            try: s['profile'].update(json.loads(raw.strip().splitlines()[0]))
            except Exception: pass
            answer=answer.strip()
        s['messages'].append({'role':'assistant','text':answer})
        return {'session_id':sid,'reply':answer,'profile':s['profile']}
    finally: s['lock']=False
@app.post('/api/sessions/{sid}/finish')
async def finish(sid:str):
    s=STATES.get(sid)
    if not s: raise HTTPException(404,'Session not active on this instance')
    s['status']='completed'; await save(s); return {'status':'saved','session_id':sid}
@app.get('/api/profile/{sid}')
async def profile(sid:str):
    if sid in STATES: return {'profile':STATES[sid]['profile']}
    if DB:
        async with DB() as db:
            row=await db.get(Conversation,sid)
            if row: return {'profile':row.profile,'status':row.status}
    raise HTTPException(404,'Profile not found')
@app.post('/api/call')
async def call(data:Call,authorization:str|None=Header(default=None)):
    token=os.getenv('API_ADMIN_TOKEN')
    if token and authorization!=f'Bearer {token}': raise HTTPException(401,'Invalid bearer token')
    required=['EXOTEL_API_KEY','EXOTEL_API_TOKEN','EXOTEL_ACCOUNT_SID','EXOTEL_CALLER_ID','PUBLIC_BASE_URL']
    if any(not os.getenv(k) for k in required): raise HTTPException(503,'Exotel environment variables are not configured')
    if not DB: raise HTTPException(503,'DATABASE_URL required for phone call sessions')
    s=await start(data,'call'); await save(s) # durable initial row before dialing
    url=f"https://api.exotel.com/v1/Accounts/{os.environ['EXOTEL_ACCOUNT_SID']}/Calls/connect"
    payload={'From':data.phone_number,'CallerId':os.environ['EXOTEL_CALLER_ID'],'StreamUrl':os.environ['PUBLIC_BASE_URL'].rstrip('/')+'/exotel/media','StreamType':'bidirectional'}
    try:
        async with httpx.AsyncClient(timeout=25) as c: r=await c.post(url,data=payload,auth=(os.environ['EXOTEL_API_KEY'],os.environ['EXOTEL_API_TOKEN'])); r.raise_for_status()
    except Exception as e:
        s['status']='call_failed'; await save(s); log.exception('Exotel call failed'); raise HTTPException(502,'Exotel call initiation failed') from e
    return {'status':'accepted','session_id':s['session_id'],'exotel_response':r.json() if r.content else {}}
@app.websocket('/exotel/media')
async def media(ws):
    await ws.accept(); await ws.close(code=1011,reason='Port the original notebook Gemini Live audio bridge before enabling phone calls')
