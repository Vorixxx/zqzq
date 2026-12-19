import json
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

import edge_tts
import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

app = FastAPI(title="Zaqzaq Cloud Brain")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DEFAULT_VOICE = os.environ.get("ZAQZAQ_VOICE", "ar-EG-ShakirNeural")
MEMORY_FILE = Path(os.environ.get("MEMORY_FILE", "/tmp/zaqzaq_memory.json"))

LATEST_JOB = None
LATEST_AUDIO_BYTES = b""
CHAT_HISTORY: list[dict] = []


def load_memory() -> dict:
    if MEMORY_FILE.exists():
        try:
            return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "profile": "المستخدم اسمه محمد من مدينة بيلا محافظة كفر الشيخ، بيصنع روبوت زقزق.",
        "facts": [],
    }


def save_memory(mem: dict) -> None:
    MEMORY_FILE.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")


def build_system_prompt() -> str:
    mem = load_memory()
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
  <p class="sub">تكلم بحرية من غير ما تدوس كل شوية — الصوت هيطلع من سماعة زقزق!</p>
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
let autoMode = false;
let sleeping = false;
let busy = false;
let audioCtx, analyser, micStream, mediaRecorder;
let chunks = [];
let speakingNow = false;
let silenceStart = 0;
let rafId = null;

const autoBtn = document.getElementById('autoBtn');
const hint = document.getElementById('hint');
const log = document.getElementById('log');
const lvl = document.getElementById('lvl');

autoBtn.onclick = async () => {
  if (!autoMode) {
    await startHandsFree();
  } else {
    stopHandsFree();
  }
};

async function startHandsFree() {
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const src = audioCtx.createMediaStreamSource(micStream);
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    src.connect(analyser);

    autoMode = true;
    sleeping = false;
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

  const THRESHOLD = 18;
  const SILENCE_MS = 1200;

  if (!busy && !sleeping) {
    if (avg > THRESHOLD) {
      silenceStart = 0;
      if (!speakingNow) {
        speakingNow = true;
        startClip();
      }
    } else if (speakingNow) {
      if (!silenceStart) silenceStart = Date.now();
      else if (Date.now() - silenceStart > SILENCE_MS) {
        speakingNow = false;
        silenceStart = 0;
        stopAndSendClip();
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
    if (blob.size > 2500) {
      await sendAudio(blob);
    } else {
      busy = false;
    }
  };
  mediaRecorder.start();
  autoBtn.classList.add('rec');
  hint.innerText = 'بيسمعك دلوقتي...';
}

function stopAndSendClip() {
  busy = true;
  autoBtn.classList.remove('rec');
  hint.innerText = 'زقزق بيفكر...';
  if (mediaRecorder && mediaRecorder.state === 'recording') {
    mediaRecorder.stop();
  } else {
    busy = false;
  }
}

async function sendAudio(blob) {
  const fd = new FormData();
  fd.append('audio', blob, 'voice.webm');
  log.innerText = '⏳ جاري الفهم والرد...';
  try {
    const r = await fetch('/api/talk', { method: 'POST', body: fd });
    const d = await r.json();
    showResult(d);
  } catch (e) {
    log.innerText = '❌ خطأ اتصال: ' + e.message;
  }
  // استنى شوية عشان ما يلقطش صدى صوته
  setTimeout(() => { busy = false; if (autoMode && !sleeping) hint.innerText = 'الاستماع التلقائي شغال — اتكلم عادي!'; }, 1800);
}

async function sendText() {
  const input = document.getElementById('txt');
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  sleeping = false;
  const fd = new FormData();
  fd.append('text', text);
  log.innerText = '⏳ زقزق بيفكر...';
  const r = await fetch('/api/talk', { method: 'POST', body: fd });
  const d = await r.json();
  showResult(d);
}

function showResult(d) {
  if (d.error) {
    log.innerText = '❌ ' + d.error;
    return;
  }
  log.innerText = `أنت: ${d.user_text}\nزقزق (${d.mood}): ${d.reply}`;
  if (d.sleep) {
    sleeping = true;
    stopHandsFree();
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


async def ask_groq_llm(user_text: str) -> dict:
    global CHAT_HISTORY
    messages = [{"role": "system", "content": build_system_prompt()}]
    messages.extend(CHAT_HISTORY[-8:])
    messages.append({"role": "user", "content": user_text})

    async with httpx.AsyncClient(timeout=30) as client:
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "llama-3.3-70b-versatile",
            "temperature": 0.6,
            "max_tokens": 220,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        resp = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=500, detail=f"Groq LLM error: {resp.text}")
        raw = resp.json()["choices"][0]["message"]["content"]
        parsed = json.loads(raw)

        reply = parsed.get("reply", "أهلاً بيك يا صاحبي!")
        CHAT_HISTORY.append({"role": "user", "content": user_text})
        CHAT_HISTORY.append({"role": "assistant", "content": reply})
        CHAT_HISTORY = CHAT_HISTORY[-12:]

        remember = parsed.get("remember", "").strip()
        if remember:
            mem = load_memory()
            if remember not in mem["facts"]:
                mem["facts"].append(remember)
                mem["facts"] = mem["facts"][-30:]
                save_memory(mem)

        return {
            "mood": parsed.get("mood", "happy"),
            "reply": reply,
            "sleep": bool(parsed.get("sleep", False)),
        }


async def text_to_esp32_wav(text: str, voice: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmpdir:
        mp3_path = Path(tmpdir) / "speech.mp3"
        wav_path = Path(tmpdir) / "speech.wav"
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(str(mp3_path))
        cmd = [
            "ffmpeg", "-y", "-i", str(mp3_path),
            "-ac", "1", "-ar", "8000", "-acodec", "pcm_u8",
            str(wav_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return wav_path.read_bytes()


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML_PAGE


@app.get("/api/memory")
async def get_memory():
    return load_memory()


@app.post("/api/memory")
async def update_memory(profile: str = Form(...)):
    mem = load_memory()
    mem["profile"] = profile.strip()
    save_memory(mem)
    return {"ok": True}


@app.post("/api/memory/clear")
async def clear_facts():
    mem = load_memory()
    mem["facts"] = []
    save_memory(mem)
    return {"ok": True}


@app.post("/api/talk")
async def talk(
    text: str = Form(default=""),
    voice: str = Form(default=DEFAULT_VOICE),
    audio: UploadFile | None = File(default=None),
):
    global LATEST_JOB, LATEST_AUDIO_BYTES
    if not GROQ_API_KEY:
        return {"error": "GROQ_API_KEY مش متضاف في إعدادات Hugging Face (Secrets)."}

    user_text = text.strip()
    if audio is not None:
        audio_bytes = await audio.read()
        user_text = await transcribe_groq(audio_bytes, audio.filename or "voice.webm")

    if not user_text:
        return {"error": "ما سمعتش حاجة واضحة."}

    ai = await ask_groq_llm(user_text)
    wav_bytes = await text_to_esp32_wav(ai["reply"], voice)

    job_id = str(uuid.uuid4())[:8]
    LATEST_AUDIO_BYTES = wav_bytes
    LATEST_JOB = {
        "id": job_id,
        "mood": ai["mood"],
        "reply": ai["reply"],
        "sleep": ai["sleep"],
    }
    return {"id": job_id, "user_text": user_text, **ai}


@app.get("/esp/poll")
async def esp_poll():
    if LATEST_JOB is None:
        return {"has_job": False}
    return {"has_job": True, **LATEST_JOB}


@app.get("/esp/audio/{job_id}")
async def esp_audio(job_id: str):
    global LATEST_JOB
    if LATEST_JOB is None or LATEST_JOB["id"] != job_id or not LATEST_AUDIO_BYTES:
        raise HTTPException(status_code=404, detail="No audio")
    data = LATEST_AUDIO_BYTES
    LATEST_JOB = None
    return Response(content=data, media_type="audio/wav")
