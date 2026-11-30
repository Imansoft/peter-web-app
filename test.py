"""
End-to-end test for the Audio & Signal API.

Usage:
    pip install requests
    export BASE_URL=https://your-app.vercel.app
    export API_KEY=your-api-key        # or just keep it in a .env file next to test.py
    python test.py
"""
import io
import json
import math
import os
import struct
import sys
import wave

import requests

def load_dotenv(path=".env"):
    """Tiny .env loader (no extra package). Real environment variables win."""
    if not os.path.exists(path):
        return
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

BASE_URL = os.getenv("BASE_URL", "https://peter-web-app-zzna.vercel.app/").rstrip("/")
API_KEY = os.getenv("API_KEY")
HEADERS = {"x-api-key": API_KEY} if API_KEY else {}
TIMEOUT = 30

results = []


def check(name, condition, detail=""):
    results.append(condition)
    print(f"  [{'PASS' if condition else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not condition else ""))
    return condition


def make_wav(seconds=1, freq=440, rate=16000) -> bytes:
    """Generate a small sine-wave WAV in memory so no sample file is needed."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(rate * seconds)
        )
        w.writeframes(frames)
    return buf.getvalue()


def section(title):
    print(f"\n== {title} ==")


def main():
    print(f"Testing {BASE_URL}  (api key: {'set' if API_KEY else 'not set'})")
    wav = make_wav()

    # ---------------------------------------------------------------- health
    section("Health")
    r = requests.get(f"{BASE_URL}/", timeout=TIMEOUT)
    check("GET / returns 200", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")

    # ------------------------------------------------------------------ auth
    if API_KEY:
        section("Auth")
        r = requests.get(f"{BASE_URL}/audio", timeout=TIMEOUT)
        check("No key -> 401", r.status_code == 401, f"got {r.status_code}")
        r = requests.get(f"{BASE_URL}/audio", headers={"x-api-key": "wrong"}, timeout=TIMEOUT)
        check("Wrong key -> 401", r.status_code == 401, f"got {r.status_code}")

    # ------------------------------------------------- 1) receive audio
    section("POST /audio (receive audio)")
    audio_id = None
    r = requests.post(
        f"{BASE_URL}/audio", headers=HEADERS, timeout=TIMEOUT,
        files={"file": ("test.wav", wav, "audio/wav")},
    )
    ok = check("Upload WAV -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")
    if ok:
        body = r.json()
        audio_id = body.get("id")
        check("Response has id", bool(audio_id))
        check("Reported size matches", body.get("size_bytes") == len(wav),
              f"expected {len(wav)}, got {body.get('size_bytes')}")

    r = requests.post(
        f"{BASE_URL}/audio", headers=HEADERS, timeout=TIMEOUT,
        files={"file": ("notes.txt", b"not audio", "text/plain")},
    )
    check("Non-audio file -> 400", r.status_code == 400, f"got {r.status_code}")

    # ------------------------------------------------- 3) send audio
    section("GET /audio/{id} (send audio)")
    if audio_id:
        r = requests.get(f"{BASE_URL}/audio/{audio_id}", headers=HEADERS,
                         timeout=TIMEOUT, allow_redirects=False)
        check("Returns redirect (307)", r.status_code == 307, f"got {r.status_code}")
        signed_url = r.headers.get("location")
        check("Redirect has signed URL", bool(signed_url))

        if signed_url:
            # Signed URL needs no API key; fetch the file straight from Supabase
            dl = requests.get(signed_url, timeout=TIMEOUT)
            check("Signed URL downloads (200)", dl.status_code == 200, f"got {dl.status_code}")
            check("Downloaded bytes == uploaded bytes", dl.content == wav,
                  f"uploaded {len(wav)} bytes, got {len(dl.content)}")
    else:
        check("Skipped (upload failed)", False)

    r = requests.get(f"{BASE_URL}/audio/00000000-0000-0000-0000-000000000000",
                     headers=HEADERS, timeout=TIMEOUT, allow_redirects=False)
    check("Unknown id -> 404", r.status_code == 404, f"got {r.status_code}")

    section("GET /audio (list)")
    r = requests.get(f"{BASE_URL}/audio", headers=HEADERS, timeout=TIMEOUT)
    check("List -> 200", r.status_code == 200, f"got {r.status_code}")
    if r.status_code == 200 and audio_id:
        check("Uploaded file appears in list", any(a["id"] == audio_id for a in r.json()))

    # ------------------------------------------ large upload (signed URL)
    section("POST /audio/upload-url (large-file flow)")
    r = requests.post(f"{BASE_URL}/audio/upload-url", headers=HEADERS, timeout=TIMEOUT,
                      params={"filename": "big.wav", "content_type": "audio/wav"})
    ok = check("Get signed upload URL -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")
    if ok:
        info = r.json()
        big_id, upload_url = info.get("id"), info.get("upload_url")
        check("Response has id + upload_url", bool(big_id and upload_url))
        if upload_url:
            up = requests.put(upload_url, data=wav, headers={"Content-Type": "audio/wav"}, timeout=TIMEOUT)
            check("PUT audio to signed URL succeeds", up.status_code in (200, 201),
                  f"got {up.status_code}: {up.text[:300]}")
            if up.status_code in (200, 201):
                r = requests.get(f"{BASE_URL}/audio/{big_id}", headers=HEADERS,
                                 timeout=TIMEOUT, allow_redirects=False)
                dl = requests.get(r.headers["location"], timeout=TIMEOUT) if r.status_code == 307 else None
                check("Large-flow audio downloads back intact", bool(dl) and dl.content == wav)

    # ------------------------------------------------- 2) receive signals
    section("POST /signals (receive signals)")
    json_headers = {**HEADERS, "Content-Type": "application/json"}

    r = requests.post(f"{BASE_URL}/signals", headers=json_headers, timeout=TIMEOUT,
                      data=json.dumps({"sensor": "temp", "value": 42, "tag": "test-json-object"}))
    check("JSON object -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")

    r = requests.post(f"{BASE_URL}/signals", headers=json_headers, timeout=TIMEOUT,
                      data=json.dumps([1, 2, 3]))
    check("JSON array -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")

    r = requests.post(f"{BASE_URL}/signals", headers=json_headers, timeout=TIMEOUT,
                      data=json.dumps("test-json-string"))
    check("JSON string -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")

    r = requests.post(f"{BASE_URL}/signals", headers={**HEADERS, "Content-Type": "text/plain"},
                      timeout=TIMEOUT, data="test-plain-text-signal")
    check("Plain text -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")

    file_payload = json.dumps({"source": "file", "tag": "test-json-file"}).encode()
    r = requests.post(f"{BASE_URL}/signals", headers=HEADERS, timeout=TIMEOUT,
                      files={"file": ("signal.json", file_payload, "application/json")})
    check(".json file upload -> 200", r.status_code == 200, f"got {r.status_code}: {r.text[:300]}")

    r = requests.post(f"{BASE_URL}/signals", headers={**HEADERS, "Content-Type": "text/plain"},
                      timeout=TIMEOUT, data="   ")
    check("Empty body -> 400", r.status_code == 400, f"got {r.status_code}")

    section("GET /signals (list)")
    r = requests.get(f"{BASE_URL}/signals", headers=HEADERS, timeout=TIMEOUT, params={"limit": 20})
    ok = check("List -> 200", r.status_code == 200, f"got {r.status_code}")
    if ok:
        payloads = [s["payload"] for s in r.json()]
        check("JSON object was stored", any(isinstance(p, dict) and p.get("tag") == "test-json-object" for p in payloads))
        check("JSON string was stored", "test-json-string" in payloads)
        check("Plain text was stored", "test-plain-text-signal" in payloads)
        check("File upload was stored", any(isinstance(p, dict) and p.get("tag") == "test-json-file" for p in payloads))

    # --------------------------------------------------------------- summary
    passed = sum(results)
    print(f"\n{passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as e:
        print(f"\nCould not reach {BASE_URL}: {e}")
        sys.exit(2)