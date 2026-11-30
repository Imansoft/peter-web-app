import json
import os
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from core import db, require_key

app = FastAPI(title="Audio & Signal API")

BUCKET = os.getenv("SUPABASE_AUDIO_BUCKET", "audio")
MAX_DIRECT_UPLOAD = 4 * 1024 * 1024  # Vercel rejects bodies over ~4.5 MB


UI_FILE = Path(__file__).parent / "static" / "index.html"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def ui():
    return UI_FILE.read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


# 1) RECEIVE AUDIO ---------------------------------------------------------
@app.post("/audio", dependencies=[Depends(require_key)])
def receive_audio(file: UploadFile = File(...)):
    """Direct upload for small files (<= ~4 MB). For bigger ones use /audio/upload-url."""
    if not (file.content_type or "").startswith("audio/"):
        raise HTTPException(400, "Upload must be an audio file (audio/*)")

    data = file.file.read()
    if len(data) > MAX_DIRECT_UPLOAD:
        raise HTTPException(413, "Too large for direct upload; use POST /audio/upload-url")

    suffix = Path(file.filename or "").suffix or ".wav"
    path = f"{uuid.uuid4().hex}{suffix}"
    db().storage.from_(BUCKET).upload(path, data, {"content-type": file.content_type})

    row = db().table("audio_files").insert({
        "storage_path": path,
        "filename": file.filename,
        "content_type": file.content_type,
        "size_bytes": len(data),
    }).execute().data[0]
    return {"id": row["id"], "size_bytes": len(data)}


@app.post("/audio/upload-url", dependencies=[Depends(require_key)])
def audio_upload_url(filename: str = "audio.wav", content_type: str = "audio/wav"):
    """Step 1 of a large upload: returns a signed URL the client PUTs the file to
    directly (bypassing Vercel's body limit). The audio is then available at GET /audio/{id}."""
    suffix = Path(filename).suffix or ".wav"
    path = f"{uuid.uuid4().hex}{suffix}"
    signed = db().storage.from_(BUCKET).create_signed_upload_url(path)

    row = db().table("audio_files").insert({
        "storage_path": path,
        "filename": filename,
        "content_type": content_type,
    }).execute().data[0]
    return {"id": row["id"], "upload_url": signed["signed_url"], "token": signed["token"]}


# 2) RECEIVE SIGNALS (JSON body, JSON string, plain text, or a .json file) --
@app.post("/signals", dependencies=[Depends(require_key)])
async def receive_signal(request: Request):
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        upload = next((v for v in form.values() if hasattr(v, "read")), None)
        if upload is None:
            raise HTTPException(400, "No file found in form data")
        raw = (await upload.read()).decode("utf-8")
    else:
        raw = (await request.body()).decode("utf-8")

    if not raw.strip():
        raise HTTPException(400, "Empty body")

    try:
        payload = json.loads(raw)  # JSON object / array / JSON string
    except json.JSONDecodeError:
        payload = raw  # plain text

    row = db().table("signals").insert({"payload": payload}).execute().data[0]
    return {"id": row["id"], "status": "received"}


@app.get("/signals", dependencies=[Depends(require_key)])
def list_signals(limit: int = 20):
    res = (db().table("signals").select("*")
           .order("created_at", desc=True).limit(min(limit, 100)).execute())
    return res.data


# 3) SEND AUDIO ------------------------------------------------------------
@app.get("/audio/{audio_id}", dependencies=[Depends(require_key)])
def send_audio(audio_id: str):
    """Redirects to a short-lived signed URL so audio streams straight from Supabase."""
    res = db().table("audio_files").select("storage_path").eq("id", audio_id).execute()
    if not res.data:
        raise HTTPException(404, "Audio not found")
    signed = db().storage.from_(BUCKET).create_signed_url(res.data[0]["storage_path"], 300)
    url = signed.get("signedURL") or signed.get("signedUrl")
    return RedirectResponse(url, status_code=307)


@app.get("/audio", dependencies=[Depends(require_key)])
def list_audio(limit: int = 20):
    res = (db().table("audio_files").select("id, filename, content_type, size_bytes, created_at")
           .order("created_at", desc=True).limit(min(limit, 100)).execute())
    return res.data


from plant import router as plant_router  # noqa: E402

app.include_router(plant_router)
