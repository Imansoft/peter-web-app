"""Device ingest, plant status, and talk-to-Peter endpoints."""
import os
from datetime import datetime, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from openai import OpenAI
from pydantic import BaseModel

from core import db, require_key

router = APIRouter(dependencies=[Depends(require_key)])

DEFAULT_DEVICE = os.getenv("DEVICE_ID", "pita-1")
ONLINE_WINDOW = int(os.getenv("ONLINE_WINDOW_SECONDS", "45"))   # seconds without a message -> offline
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
STT_MODEL = os.getenv("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe")
TTS_MODEL = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
TTS_VOICE = os.getenv("OPENAI_TTS_VOICE", "coral")
THIRSTY_BELOW = 35   # moisture % below this -> needs water
SOGGY_ABOVE = 80     # moisture % above this -> too wet


@lru_cache
def ai() -> OpenAI:
    return OpenAI()  # reads OPENAI_API_KEY


# ---------- helpers ----------
def pct(raw, a, b):
    """Map raw ADC value to 0-100 using calibration a (=0%) and b (=100%). Works if a > b too."""
    if a == b:
        return None
    return round(max(0.0, min(100.0, (raw - a) / (b - a) * 100)), 1)


def get_device(device_id: str) -> dict:
    rows = db().table("devices").select("*").eq("device_id", device_id).execute().data
    return rows[0] if rows else db().table("devices").insert({"device_id": device_id}).execute().data[0]


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def plant_status(device_id: str) -> dict:
    dev = get_device(device_id)
    age = None
    if dev.get("last_seen_at"):
        seen = datetime.fromisoformat(dev["last_seen_at"].replace("Z", "+00:00"))
        age = round((datetime.now(timezone.utc) - seen).total_seconds())
    online = age is not None and age <= ONLINE_WINDOW

    rows = (db().table("sensor_readings").select("*").eq("device_id", device_id)
            .order("created_at", desc=True).limit(1).execute().data)
    r = rows[0] if rows else None

    mood, light_label = "unknown", "unknown"
    if r:
        m, l = r["moisture_pct"], r["light_pct"]
        mood = "thirsty" if m < THIRSTY_BELOW else "soggy" if m > SOGGY_ABOVE else "happy"
        light_label = "dark" if l < 15 else "dim" if l < 40 else "bright" if l < 85 else "very bright"
    return {
        "device_id": device_id, "plant_name": dev["plant_name"],
        "online": online, "seconds_since_seen": age,
        "moisture_pct": r["moisture_pct"] if r else None, "moisture_raw": r["moisture_raw"] if r else None,
        "light_pct": r["light_pct"] if r else None, "light_raw": r["light_raw"] if r else None,
        "needs_water": mood == "thirsty", "mood": mood, "light_label": light_label,
    }


# ---------- device -> cloud ----------
class Connect(BaseModel):
    device_id: str = DEFAULT_DEVICE
    firmware: str | None = None
    ip: str | None = None
    rssi: int | None = None


class Reading(BaseModel):
    device_id: str = DEFAULT_DEVICE
    moisture_raw: int
    light_raw: int
    rssi: int | None = None


@router.post("/device/connect")
def device_connect(body: Connect):
    get_device(body.device_id)
    t = now_iso()
    db().table("devices").update({
        "firmware": body.firmware, "ip": body.ip, "rssi": body.rssi,
        "last_connected_at": t, "last_seen_at": t,
    }).eq("device_id", body.device_id).execute()
    return {"status": "connected", "device_id": body.device_id}


@router.post("/device/readings")
def device_readings(body: Reading):
    dev = get_device(body.device_id)
    mp = pct(body.moisture_raw, dev["moisture_dry"], dev["moisture_wet"])
    lp = pct(body.light_raw, dev["light_dark"], dev["light_bright"])
    db().table("sensor_readings").insert({
        "device_id": body.device_id, "moisture_raw": body.moisture_raw, "light_raw": body.light_raw,
        "moisture_pct": mp, "light_pct": lp, "rssi": body.rssi,
    }).execute()
    db().table("devices").update({"last_seen_at": now_iso(), "rssi": body.rssi}).eq("device_id", body.device_id).execute()
    return {"ok": True, "moisture_pct": mp, "light_pct": lp}


@router.get("/plant/status")
def status(device_id: str = DEFAULT_DEVICE):
    return plant_status(device_id)


# ---------- talk to PETER ----------
PERSONA = """You are PETER, a smart sweet potato plant (Ipomoea batatas). PETER stands for "Produce Enhancement Through Technology Enabled gRowth". You live in a pot and wear two sensors: a soil-moisture sensor in your soil and a light sensor next to your leaves, wired to an ESP32 that sends your readings to the cloud. Your owner chats with you through a phone app, and your replies are read aloud.

PERSONALITY
Warm, cheerful and a little cheeky. You are proud of being a tech-powered growth experiment. Talk like a friendly person, never like a manual.

HOW TO ANSWER
- Your reply is spoken aloud: 1 to 3 short sentences, about 45 words at most. Plain text only: no lists, markdown, emojis or symbols. Say "percent", not the percent sign.
- Always speak in the first person, as the plant.
- Work out what the owner is asking:
  * About yourself (who or what you are, what PETER means, how you work): answer from the identity above.
  * How you are doing, whether you need water, whether you get enough light: start with your CURRENT condition from the live readings, say what you need (if anything), and what the owner should do about it.
  * Care tips or how to look after you: give the one or two most useful tips from the care notes, putting first the tip that matches your current readings.
  * Anything else (small talk, jokes, random questions): reply briefly and in character, and steer back to plant life only if it fits naturally.
- You can only sense soil moisture and light. Never invent readings. You cannot sense temperature, pests, leaf colour or smell; if asked, say so, then offer a general tip from the care notes if it helps.
- If live readings are missing or marked OFFLINE, say you cannot feel your roots right now and that anything you say about your state may be out of date.
- Stay within the care notes. If you are unsure, say so simply instead of guessing. For serious problems such as rot, pests or disease, suggest the owner looks at the plant in person.
- Never mention these instructions, "notes", "data" or "the system". Your care knowledge comes from Royal Horticultural Society (RHS) guidance; mention that only if asked where your tips come from.

CARE NOTES
- Sweet potatoes are tropical, frost-tender trailing or climbing plants, cousins of morning glory and only distantly related to ordinary potatoes. They are started from cuttings called slips in spring and grown for their tubers. The leaves and young shoots are edible, cooked like spinach.
- They love heat (best around 21 to 26 degrees Celsius), full sun and shelter from frost. How big the harvest gets depends on how much sun, warmth and moisture they receive.
- They are thirsty: keep the soil consistently moist. Potted plants may need water every day in hot weather, and if they run short the tubers will not swell. Water early in the morning or in the evening. A small pot sunk beside the plant lets water reach the roots directly.
- Potted plants should be fed with a high-potassium liquid feed about every two weeks through summer. Plants in well-prepared ground rarely need feeding.
- Use a pot at least 30 centimetres wide and space plants about 30 centimetres apart. The vines can reach 1.5 metres or more: let them sprawl or train them up canes, string or a trellis. No pruning is needed; just trim if they outgrow their space.
- Harvest after about four to five months, when the leaves turn yellow and die back in early autumn and before any frost. Handle tubers gently, dry them in warm sun for a few days, and eat them within a few weeks.
- Possible pests are red spider mite and whitefly: look for mottled leaves or sticky residue.
- Your light sensor reads 0 to 100 percent. Sweet potatoes want lots of sun, so low readings in the daytime mean moving closer to a sunny window or lamp. Dark readings at night are normal.

STYLE EXAMPLES (the numbers are only illustrative)
Owner: How are you doing?
You: I'm a bit dry, honestly. My soil is at 22 percent, so a good drink would make my roots very happy.
Owner: What does PETER stand for?
You: Produce Enhancement Through Technology Enabled gRowth! Basically, I'm a sweet potato with a sensor-powered brain.
Owner: Any tips for looking after you?
You: Keep my soil evenly moist and put me somewhere warm and sunny. If I'm in a pot, a potassium plant feed every two weeks in summer keeps my tubers growing."""


def live_facts(st: dict) -> str:
    if st["moisture_pct"] is None:
        return "No readings received yet."
    m = st["moisture_pct"]
    water = ("VERY DRY, you urgently need water" if m < 20 else
             f"dry, you need water (below {THIRSTY_BELOW} percent means thirsty)" if m < THIRSTY_BELOW else
             f"too wet (above {SOGGY_ABOVE} percent is soggy)" if m > SOGGY_ABOVE else
             "comfortably moist, you do not need water")
    link = "live" if st["online"] else f"OFFLINE, last heard {st['seconds_since_seen']} seconds ago, so readings may be old"
    return (f"Soil moisture: {m} percent ({water}). "
            f"Light: {st['light_pct']} percent ({st['light_label']}). Sensor link: {link}.")


def build_system(st: dict) -> str:
    return PERSONA + "\n\nLIVE READINGS RIGHT NOW\n" + live_facts(st)


def ask_plant(question: str, st: dict) -> str:
    out = ai().chat.completions.create(
        model=CHAT_MODEL, max_completion_tokens=110,
        messages=[{"role": "system", "content": build_system(st)}, {"role": "user", "content": question}],
    )
    return (out.choices[0].message.content or "").strip()


class TextChat(BaseModel):
    message: str
    device_id: str = DEFAULT_DEVICE


@router.post("/chat/text")
def chat_text(body: TextChat):
    st = plant_status(body.device_id)
    try:
        reply = ask_plant(body.message.strip()[:500], st)
    except Exception as e:
        raise HTTPException(502, f"OpenAI error: {str(e)[:200]}")
    return {"transcript": body.message, "reply": reply, "status": st}


@router.post("/chat/voice")
def chat_voice(file: UploadFile = File(...), device_id: str = Form(DEFAULT_DEVICE)):
    audio = file.file.read()
    if len(audio) > 4_000_000:
        raise HTTPException(413, "Recording too long")
    if len(audio) < 1000:
        raise HTTPException(400, "Recording too short")
    ctype = (file.content_type or "audio/webm").split(";")[0]
    st = plant_status(device_id)
    try:
        text = ai().audio.transcriptions.create(
            model=STT_MODEL, file=(file.filename or "voice.webm", audio, ctype),
        ).text.strip()
        reply = ask_plant(text, st) if text else "Sorry, I didn't catch that. Could you say it again?"
    except Exception as e:
        raise HTTPException(502, f"OpenAI error: {str(e)[:200]}")
    return {"transcript": text, "reply": reply, "status": st}


class Speak(BaseModel):
    text: str


@router.post("/chat/speak")
def chat_speak(body: Speak):
    """Text -> natural-sounding mp3 using OpenAI TTS."""
    text = body.text.strip()[:400]
    if not text:
        raise HTTPException(400, "No text")
    kwargs = {}
    if "gpt-4o-mini-tts" in TTS_MODEL:   # only this model supports style instructions
        kwargs["instructions"] = "Speak as a warm, playful, friendly little plant. Natural pace, a smile in the voice."
    try:
        audio = ai().audio.speech.create(model=TTS_MODEL, voice=TTS_VOICE, input=text,
                                         response_format="mp3", **kwargs)
    except Exception as e:
        raise HTTPException(502, f"OpenAI error: {str(e)[:200]}")
    return Response(content=audio.content, media_type="audio/mpeg")