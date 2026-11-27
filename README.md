# Audio & Signal API

    pip install -r requirements.txt
    uvicorn main:app --reload

Docs: http://127.0.0.1:8000/docs

## Try it

    # 1. Upload audio
    curl -F "file=@sample.wav;type=audio/wav" http://127.0.0.1:8000/audio

    # 2. Send a signal (JSON, string, or text)
    curl -X POST http://127.0.0.1:8000/signals -H "Content-Type: application/json" -d '{"sensor":"temp","value":42}'
    curl -X POST http://127.0.0.1:8000/signals -F "file=@signal.json"

    # 3. Download audio
    curl http://127.0.0.1:8000/audio/<id> -o out.wav
