import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

app = FastAPI(title="Audio & Signal API")

AUDIO_DIR = Path("storage/audio")
SIGNALS_DIR = Path("storage/signals")
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
SIGNALS_DIR.mkdir(parents=True, exist_ok=True)


# 1) RECEIVE AUDIO ---------------------------------------------------------
@app.post("/audio")
async def receive_audio(file: UploadFile = File(...)):
    if not (file.content_type or "").startswith("audio/"):
        raise HTTPException(400, "Upload must be an audio file (audio/*)")

    suffix = Path(file.filename or "").suffix or ".wav"
    audio_id = uuid.uuid4().hex
    path = AUDIO_DIR / f"{audio_id}{suffix}"
    path.write_bytes(await file.read())

    return {"id": audio_id, "filename": path.name, "bytes": path.stat().st_size}


# 2) RECEIVE SIGNALS (JSON body, JSON string, plain text, or a .json file) --
@app.post("/signals")
async def receive_signal(request: Request):
    content_type = request.headers.get("content-type", "")

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = next((v for v in form.values() if hasattr(v, "read")), None)
        if upload is None:
            raise HTTPException(400, "No file found in form data")
        raw = (await upload.read()).decode("utf-8")
    else:
        raw = (await request.body()).decode("utf-8")

    try:
        payload = json.loads(raw)  # works for JSON objects, arrays, JSON strings
    except json.JSONDecodeError:
        payload = raw  # fall back to treating it as plain text

    signal_id = uuid.uuid4().hex
    record = {
        "id": signal_id,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    (SIGNALS_DIR / f"{signal_id}.json").write_text(json.dumps(record, indent=2))
    return {"id": signal_id, "status": "received"}


# 3) SEND AUDIO ------------------------------------------------------------
@app.get("/audio/{audio_id}")
async def send_audio(audio_id: str):
    matches = list(AUDIO_DIR.glob(f"{audio_id}.*"))
    if not matches:
        raise HTTPException(404, "Audio not found")
    return FileResponse(matches[0])


@app.get("/audio")
async def list_audio():
    return [p.stem for p in AUDIO_DIR.iterdir() if p.is_file()]
