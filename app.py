import base64
import io
import json
import os
import uuid
import wave
from pathlib import Path

import av
import edge_tts
import httpx
from gtts import gTTS
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

app = FastAPI(title="Zaqzaq Cloud Brain")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DEFAULT_VOICE = os.environ.get("ZAQZAQ_VOICE", "ar-EG-ShakirNeural")
KV_URL = (os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL") or "").strip()
KV_TOKEN = (os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN") or "").strip()

MEMORY_FILE = Path("/tmp/zaqzaq_memory.json")
LOCAL_JOB = None
LOCAL_AUDIO = b""
CHAT_HISTORY: list[dict] = []


async def kv_get(key: str) -> str | None:
    if not KV_URL or not KV_TOKEN:
        return None
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{KV_URL}/get/{key}",
            headers={"Authorization": f"Bearer {KV_TOKEN}"},
        )
        if r.status_code == 200:
            return r.json().get("result")
    return None


async def kv_set(key: str, value: str, ex: int | None = None) -> None:
    if not KV_URL or not KV_TOKEN:
        return
    url = f"{KV_URL}/set/{key}"
    if ex:
        url += f"?EX={ex}"
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            url,
            headers={"Authorization": f"Bearer {KV_TOKEN}"},
            content=value.encode("utf-8"),
        )


async def kv_del(key: str) -> None:
    if not KV_URL or not KV_TOKEN:
        return
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            f"{KV_URL}/del/{key}",
            headers={"Authorization": f"Bearer {KV_TOKEN}"},
        )


async def load_memory() -> dict:
    raw = await kv_get("zaqzaq_memory")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    if MEMORY_FILE.exists():
        try:
            return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "profile": "المستخدم اسمه محمد من مدينة بيلا محافظة كفر الشيخ، بيصنع روبوت زقزق.",
        "facts": [],
    }


async def save_memory(mem: dict) -> None:
    txt = json.dumps(mem, ensure_ascii=False)
    await kv_set("zaqzaq_memory", txt)
    try:
        MEMORY_FILE.write_text(txt, encoding="utf-8")
    except Exception:
        pass


async def build_system_prompt() -> str:
    mem = await load_memory()
    facts_text = "\n".join(f"- {f}" for f in mem.get("facts", [])[-20:]) or "لا توجد ملاحظات إضافية بعد."
    return f"""أنت "زقزق"، روبوت مساعد مكتبي مصري ذكي، دمه خفيف، سريع البديهة، وبتتكلم بالعامية المصرية الطبيعية.
خلي ردودك قصيرة ومباشرة (جملة أو جملتين بحد أقصى، أقل من 25 كلمة) عشان تتسمع بسرعة من السماعة.

معلوماتك عن صاحبك:
{mem.get("profile", "")}

حاجات افتكرتها عنه من كلامكم:
{facts_text}

لازم ترد بصيغة JSON فقط بدون أي كلام برا الـ JSON بالشكل ده:
{{"mood": "happy", "reply": "ردك بالعامية المصرية هنا", "remember": "", "sleep": false}}

القواعد:
- القيم المسموح بها لـ mood هي فقط: idle, happy, love, angry, sad, surprised, wink, thinking, cool, shy, excited, sleep
- لو المستخدم قالك "نام" أو "اسكت" أو "تصبح على خير"، خلي "sleep": true و "mood": "sleep" ورد بكلمة قصيرة لطيفة زي "تصبح على خير يا بطل".
- لو المستخدم قال معلومة شخصية مهمة عنه (شغله، اسمه، حاجة بيحبها، ميعاد)، اكتبها باختصار في "remember"، وإلا سيبها فاضية "".
"""


HTML_PAGE = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>زقزق - المساعد الذكي</title>
<style>
  body{font-family:system-ui,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:16px;display:flex;flex-direction:column;align-items:center}
  .card{width:100%;max-width:460px;background:#1e293b;border-radius:16px;padding:16px;box-sizing:border-box;margin-bottom:12px;box-shadow:0 6px 18px rgba(0,0,0,.35)}
  h1{margin:0 0 4px;font-size:24px;color:#38bdf8;text-align:center}
  h2{margin:0 0 10px;font-size:16px;color:#94a3b8}
  p.sub{margin:0 0 12px;font-size:13px;color:#94a3b8;text-align:center}
  .mic-btn{width:110px;height:110px;border-radius:50%;border:none;background:linear-gradient(135deg,#0284c7,#38bdf8);color:#fff;font-size:38px;cursor:pointer;display:block;margin:10px auto;box-shadow:0 0 22px rgba(56,189,248,.35);transition:.15s}
  .mic-btn.auto{background:linear-gradient(135deg,#059669,#34d399);box-shadow:0 0 25px rgba(52,211,153,.5)}
  .mic-btn.rec{background:linear-gradient(135deg,#dc2626,#f87171);transform:scale(1.07);box-shadow:0 0 30px rgba(248,113,113,.65)}
  .row{display:flex;gap:8px;margin-top:10px}
  input[type=text],textarea{width:100%;box-sizing:border-box;padding:10px;border-radius:10px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:14px}
  button.btn{background:#0284c7;color:#fff;border:none;border-radius:10px;padding:10px 14px;font-size:14px;cursor:pointer}
  button.sec{background:#334155}
  .log{background:#0f172a;border-radius:10px;padding:12px;min-height:76px;font-size:14px;line-height:1.6;color:#cbd5e1;white-space:pre-wrap}
  .bar-bg{width:100%;height:8px;background:#0f172a;border-radius:6px;overflow:hidden;margin:8px 0}
  .bar-fill{height:100%;width:0%;background:#38bdf8;transition:width .08s}
</style>
</head>
<body>
<div class="card">
  <h1>🤖 زقزق</h1>
  <p class="sub">تكلم بحرية — زقزق هيرد بصوت نقي من جهازك ويحرّك وشه قدامك!</p>
  <button id="autoBtn" class="mic-btn">🎤</button>
  <div class="bar-bg"><div id="lvl" class="bar-fill"></div></div>
  <div id="hint" style="text-align:center;font-size:13px;color:#94a3b8">اضغط مرة واحدة لتفعيل الاستماع التلقائي</div>
  <div class="row">
    <input type="text" id="txt" placeholder="أو اكتب لزقزق هنا...">
    <button class="btn" onclick="sendText()">إرسال</button>
  </div>
</div>

<div class="card">
  <div class="log" id="log">جاهز للكلام مع زقزق...</div>
</div>

<div class="card">
  <h2>🧠 ذاكرة زقزق ومعلوماتك</h2>
  <textarea id="profile" rows="3" placeholder="اكتب معلوماتك هنا (اسمك، شغلك، اهتماماتك...)"></textarea>
  <div class="row">
    <button class="btn" style="flex:1" onclick="saveProfile()">حفظ معلوماتي</button>
    <button class="btn sec" onclick="clearFacts()">مسح الملاحظات</button>
  </div>
  <div id="factsBox" style="font-size:12px;color:#94a3b8;margin-top:8px"></div>
</div>

<script>
let autoMode = false, sleeping = false, busy = false;
let audioCtx, analyser, micStream, mediaRecorder;
let chunks = [], speakingNow = false, silenceStart = 0, rafId = null;

const autoBtn = document.getElementById('autoBtn');
const hint = document.getElementById('hint');
const log = document.getElementById('log');
const lvl = document.getElementById('lvl');

autoBtn.onclick = async () => { if (!autoMode) await startHandsFree(); else stopHandsFree(); };

async function startHandsFree() {
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const src = audioCtx.createMediaStreamSource(micStream);
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    src.connect(analyser);
    autoMode = true; sleeping = false;
    autoBtn.classList.add('auto');
    hint.innerText = 'الاستماع التلقائي شغال — اتكلم عادي!';
    monitorMic();
  } catch (e) {
    log.innerText = 'تعذر فتح المايك: ' + e.message;
  }
}

function stopHandsFree() {
  autoMode = false;
  if (rafId) cancelAnimationFrame(rafId);
  if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop();
  if (micStream) micStream.getTracks().forEach(t => t.stop());
  if (audioCtx) audioCtx.close();
  autoBtn.classList.remove('auto', 'rec');
  lvl.style.width = '0%';
  hint.innerText = 'تم إيقاف المايك. اضغط لتشغيله تاني.';
}

function monitorMic() {
  if (!autoMode) return;
  const data = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(data);
  let sum = 0;
  for (let i = 0; i < data.length; i++) sum += data[i];
  const avg = sum / data.length;
  lvl.style.width = Math.min(100, avg * 2.2) + '%';

  if (!busy && !sleeping) {
    if (avg > 18) {
      silenceStart = 0;
      if (!speakingNow) { speakingNow = true; startClip(); }
    } else if (speakingNow) {
      if (!silenceStart) silenceStart = Date.now();
      else if (Date.now() - silenceStart > 1200) {
        speakingNow = false; silenceStart = 0; stopAndSendClip();
      }
    }
  }
  rafId = requestAnimationFrame(monitorMic);
}

function startClip() {
  chunks = [];
  mediaRecorder = new MediaRecorder(micStream);
  mediaRecorder.ondataavailable = e => { if (e.data.size > 0) chunks.push(e.data); };
  mediaRecorder.onstop = async () => {
    const blob = new Blob(chunks, { type: 'audio/webm' });
    if (blob.size > 2500) await sendAudio(blob);
    else busy = false;
  };
  mediaRecorder.start();
  autoBtn.classList.add('rec');
  hint.innerText = 'بيسمعك دلوقتي...';
}

function stopAndSendClip() {
  busy = true;
  autoBtn.classList.remove('rec');
  hint.innerText = 'زقزق بيفكر...';
  if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop();
  else busy = false;
}

async function sendAudio(blob) {
  const fd = new FormData();
  fd.append('audio', blob, 'voice.webm');
  log.innerText = '⏳ جاري الفهم والرد...';
  try {
    const r = await fetch('/api/talk', { method: 'POST', body: fd });
    const raw = await r.text();
    try { await showResult(JSON.parse(raw)); }
    catch { log.innerText = '❌ خطأ سيرفر (' + r.status + '): ' + raw.slice(0, 250); busy = false; }
  } catch (e) {
    log.innerText = '❌ خطأ اتصال: ' + e.message;
    busy = false;
  }
}

async function sendText() {
  const input = document.getElementById('txt');
  const text = input.value.trim();
  if (!text) return;
  input.value = ''; sleeping = false; busy = true;
  const fd = new FormData(); fd.append('text', text);
  log.innerText = '⏳ زقزق بيفكر...';
  try {
    const r = await fetch('/api/talk', { method: 'POST', body: fd });
    const raw = await r.text();
    try { await showResult(JSON.parse(raw)); }
    catch { log.innerText = '❌ خطأ سيرفر (' + r.status + '): ' + raw.slice(0, 250); busy = false; }
  } catch (e) {
    log.innerText = '❌ خطأ اتصال: ' + e.message;
    busy = false;
  }
}

async function showResult(d) {
  if (d.error || d.detail) {
    log.innerText = '❌ ' + (d.error || d.detail);
    busy = false;
    return;
  }
  log.innerText = `أنت: ${d.user_text}\nزقزق (${d.mood}): ${d.reply}`;
  if (d.audio_b64) {
    try {
      const audio = new Audio('data:audio/mp3;base64,' + d.audio_b64);
      audio.onended = () => {
        busy = false;
        if (autoMode && !sleeping) hint.innerText = 'الاستماع التلقائي شغال — اتكلم عادي!';
      };
      audio.onerror = () => { busy = false; };
      await audio.play();
    } catch (e) {
      busy = false;
    }
  } else {
    busy = false;
  }
  if (d.sleep) {
    sleeping = true; stopHandsFree();
    hint.innerText = '😴 زقزق نام! اضغط المايك عشان تصحيه.';
  }
  loadMemory();
}

async function loadMemory() {
  const r = await fetch('/api/memory');
  const m = await r.json();
  document.getElementById('profile').value = m.profile || '';
  document.getElementById('factsBox').innerText = 'ملاحظات محفوظة: ' + ((m.facts && m.facts.length) ? m.facts.join(' | ') : 'لا يوجد بعد');
}

async function saveProfile() {
  const fd = new FormData();
  fd.append('profile', document.getElementById('profile').value);
  await fetch('/api/memory', { method: 'POST', body: fd });
  alert('تم حفظ معلوماتك في ذاكرة زقزق!');
}

async function clearFacts() {
  await fetch('/api/memory/clear', { method: 'POST' });
  loadMemory();
}

loadMemory();
</script>
</body>
</html>
"""


async def transcribe_groq(audio_bytes: bytes, filename: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        files = {"file": (filename, audio_bytes, "audio/webm")}
        data = {"model": "whisper-large-v3-turbo", "language": "ar"}
        headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
        resp = await client.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers=headers,
            data=data,
            files=files,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=500, detail=f"Groq STT error: {resp.text}")
        return resp.json().get("text", "").strip()


async def pick_fallback_model(client: httpx.AsyncClient, headers: dict) -> str:
    r = await client.get("https://api.groq.com/openai/v1/models", headers=headers)
    if r.status_code == 200:
        ids = [m["id"] for m in r.json().get("data", [])]
        for preferred in ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            if preferred in ids:
                return preferred
        for mid in ids:
            if "whisper" not in mid and "guard" not in mid and "tts" not in mid and "orpheus" not in mid:
                return mid
    return "openai/gpt-oss-20b"


async def ask_groq_llm(user_text: str) -> dict:
    global CHAT_HISTORY
    sys_prompt = await build_system_prompt()
    messages = [{"role": "system", "content": sys_prompt}]
    messages.extend(CHAT_HISTORY[-8:])
    messages.append({"role": "user", "content": user_text})

    async with httpx.AsyncClient(timeout=30) as client:
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        }
        model_name = "openai/gpt-oss-20b"
        payload = {
            "model": model_name,
            "temperature": 0.6,
            "max_tokens": 600,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        resp = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        if resp.status_code == 404:
            payload["model"] = await pick_fallback_model(client, headers)
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=payload,
            )
        if resp.status_code != 200:
            raise HTTPException(status_code=500, detail=f"Groq LLM error: {resp.text}")
        raw = resp.json()["choices"][0]["message"]["content"].strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:].strip()
        try:
            parsed = json.loads(raw)
        except Exception:
            s_idx = raw.find("{")
            e_idx = raw.rfind("}")
            if s_idx >= 0 and e_idx > s_idx:
                parsed = json.loads(raw[s_idx:e_idx + 1])
            else:
                parsed = {"mood": "happy", "reply": raw[:160], "remember": "", "sleep": False}

        reply = parsed.get("reply", "أهلاً بيك يا صاحبي!")
        CHAT_HISTORY.append({"role": "user", "content": user_text})
        CHAT_HISTORY.append({"role": "assistant", "content": reply})
        CHAT_HISTORY = CHAT_HISTORY[-12:]

        remember = parsed.get("remember", "").strip()
        if remember:
            mem = await load_memory()
            if remember not in mem["facts"]:
                mem["facts"].append(remember)
                mem["facts"] = mem["facts"][-30:]
                await save_memory(mem)

        return {
            "mood": parsed.get("mood", "happy"),
            "reply": reply,
            "sleep": bool(parsed.get("sleep", False)),
        }


def mp3_to_esp32_wav(mp3_bytes: bytes) -> bytes:
    in_buf = io.BytesIO(mp3_bytes)
    out_pcm = bytearray()
    resampler = av.AudioResampler(format="u8", layout="mono", rate=8000)
    with av.open(in_buf, format="mp3") as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                out_pcm.extend(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            out_pcm.extend(bytes(resampled.planes[0]))

    # حد أقصى 100KB (~12.5 ثانية) لضمان توافق الذاكرة مع الـ ESP32
    if len(out_pcm) > 100000:
        out_pcm = out_pcm[:100000]

    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(1)
        wf.setframerate(8000)
        wf.writeframes(bytes(out_pcm))
    return wav_buf.getvalue()


async def text_to_mp3(text: str, voice: str) -> bytes:
    mp3_buf = bytearray()
    try:
        communicate = edge_tts.Communicate(text, voice)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                mp3_buf.extend(chunk["data"])
    except Exception:
        mp3_buf.clear()

    if not mp3_buf:
        tts = gTTS(text=text, lang="ar")
        g_buf = io.BytesIO()
        tts.write_to_fp(g_buf)
        mp3_buf.extend(g_buf.getvalue())

    return bytes(mp3_buf)


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML_PAGE


@app.get("/api/memory")
async def get_memory():
    return await load_memory()


@app.post("/api/memory")
async def update_memory(profile: str = Form(...)):
    mem = await load_memory()
    mem["profile"] = profile.strip()
    await save_memory(mem)
    return {"ok": True}


@app.post("/api/memory/clear")
async def clear_facts():
    mem = await load_memory()
    mem["facts"] = []
    await save_memory(mem)
    return {"ok": True}


@app.post("/api/talk")
async def talk(
    text: str = Form(default=""),
    voice: str = Form(default=DEFAULT_VOICE),
    audio: UploadFile | None = File(default=None),
):
    global LOCAL_JOB, LOCAL_AUDIO
    if not GROQ_API_KEY:
        return {"error": "GROQ_API_KEY مش متضاف في Environment Variables على Vercel."}

    user_text = text.strip()
    if audio is not None:
        audio_bytes = await audio.read()
        user_text = await transcribe_groq(audio_bytes, audio.filename or "voice.webm")

    if not user_text:
        return {"error": "ما سمعتش حاجة واضحة."}

    try:
        ai = await ask_groq_llm(user_text)
        mp3_bytes = await text_to_mp3(ai["reply"], voice)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}

    job_id = str(uuid.uuid4())[:8]
    duration_ms = max(1400, min(9000, len(ai["reply"]) * 75))
    job = {"id": job_id, "mood": ai["mood"], "duration_ms": duration_ms, "sleep": ai["sleep"]}

    if KV_URL and KV_TOKEN:
        await kv_set("zaqzaq_job", json.dumps(job, ensure_ascii=False), ex=60)
    else:
        LOCAL_JOB = job

    return {
        "id": job_id,
        "user_text": user_text,
        "audio_b64": base64.b64encode(mp3_bytes).decode("ascii"),
        **ai,
    }


@app.get("/esp/poll")
async def esp_poll():
    global LOCAL_JOB
    if KV_URL and KV_TOKEN:
        raw = await kv_get("zaqzaq_job")
        if not raw:
            return {"has_job": False}
        await kv_del("zaqzaq_job")
        return {"has_job": True, **json.loads(raw)}
    if LOCAL_JOB is None:
        return {"has_job": False}
    job = LOCAL_JOB
    LOCAL_JOB = None
    return {"has_job": True, **job}


@app.get("/esp/audio/{job_id}")
async def esp_audio(job_id: str):
    global LOCAL_JOB
    if KV_URL and KV_TOKEN:
        b64 = await kv_get(f"zaqzaq_audio_{job_id}")
        if not b64:
            raise HTTPException(status_code=404, detail="No audio")
        await kv_del("zaqzaq_job")
        await kv_del(f"zaqzaq_audio_{job_id}")
        return Response(content=base64.b64decode(b64), media_type="audio/wav")

    if LOCAL_JOB is None or LOCAL_JOB["id"] != job_id or not LOCAL_AUDIO:
        raise HTTPException(status_code=404, detail="No audio")
    data = LOCAL_AUDIO
    LOCAL_JOB = None
    return Response(content=data, media_type="audio/wav")
