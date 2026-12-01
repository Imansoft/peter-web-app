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
def ask_plant(question: str, st: dict) -> str:
    if st["moisture_pct"] is None:
        facts = "You have no sensor data yet."
    else:
        facts = (f"Soil moisture: {st['moisture_pct']}% (under {THIRSTY_BELOW}% means you need water, "
                 f"over {SOGGY_ABOVE}% means too wet; right now you are {st['mood']}). "
                 f"Light: {st['light_pct']}% ({st['light_label']}). "
                 f"Sensor connection: {'live' if st['online'] else 'OFFLINE, data may be old'}.")
    system = (f"You are {st['plant_name']}, a cheerful, slightly witty houseplant chatting with your owner. "
              "Answer in 1-2 short sentences (under 35 words), first person, plain text, no emojis. "
              "Only describe your own condition using the facts below; never invent numbers. "
              "If thirsty, ask for water; if fine, say you're okay. If the sensor is offline, say you can't feel your roots right now.\n"
              f"Facts: {facts}")
    out = ai().chat.completions.create(
        model=CHAT_MODEL, max_completion_tokens=90,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": question}],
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