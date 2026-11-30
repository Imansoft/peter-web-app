# Audio & Signal API (FastAPI + Supabase + Vercel)

## 1. Supabase
1. Create a project at supabase.com.
2. SQL Editor -> paste and run `schema.sql` (creates 2 tables + a private `audio` bucket).
3. Project Settings -> API: copy the project URL and the **service_role** key.

## 2. Run locally
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env        # fill in the values
    export $(grep -v '^#' .env | xargs)
    uvicorn main:app --reload   # docs at http://127.0.0.1:8000/docs

## 3. Deploy to Vercel
    npm i -g vercel
    vercel                      # first deploy / link project
    vercel env add SUPABASE_URL
    vercel env add SUPABASE_SERVICE_ROLE_KEY
    vercel env add API_KEY
    vercel --prod

Vercel auto-detects FastAPI from `requirements.txt` and `main.py` (`app` variable). No vercel.json needed.
Or push to GitHub and import the repo in the Vercel dashboard, adding the env vars there.

## Endpoints
| Method | Path | Purpose |
|--------|------|---------|
| POST | /audio | Upload audio (multipart, <= ~4 MB) |
| POST | /audio/upload-url | Get a signed URL to upload large audio straight to Supabase |
| POST | /signals | Receive JSON / JSON string / text / .json file |
| GET  | /signals | Latest signals |
| GET  | /audio/{id} | Redirects to a signed URL for the audio |
| GET  | /audio | List audio metadata |

## Try it
    BASE=https://your-app.vercel.app ; KEY=change-me
    curl -H "x-api-key: $KEY" -F "file=@sample.wav;type=audio/wav" $BASE/audio
    curl -H "x-api-key: $KEY" -H "Content-Type: application/json" -d '{"sensor":"temp","value":42}' $BASE/signals
    curl -L -H "x-api-key: $KEY" $BASE/audio/<id> -o out.wav




VERCEL_BASE_URL = https://peter-web-app-zzna.vercel.app/