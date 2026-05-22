# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies (Python 3.14 — pip not bundled, install via get-pip.py)
curl -sS https://bootstrap.pypa.io/get-pip.py | python3 - --user --break-system-packages
~/.local/bin/pip install -r requirements.txt --break-system-packages

# Run the dev server (from the project root)
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# Smoke-test all endpoints
curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/
curl -s -X POST http://localhost:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"youtube_url":"https://youtu.be/dQw4w9WgXcQ"}'
curl -s "http://localhost:8000/api/trending?region=KR"

# Quick unit test of analysis logic (no API key needed)
python3 - <<'EOF'
from main import extract_video_id, extract_keywords, analyze_sentiment
assert extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
assert analyze_sentiment("대박 최고 ㅋㅋ") == "positive"
assert analyze_sentiment("노잼 별로 실망") == "negative"
print("OK")
EOF
```

## Environment

Copy `.env.example` to `.env` and set `YOUTUBE_API_KEY`. The key is loaded by `python-dotenv` at import time (`load_dotenv()` top of `main.py`).

**Python 3.14 quirk:** The system Jinja2 (`/usr/lib/python3/dist-packages`) is incompatible with Python 3.14's dict hashing. `Jinja2Templates` must not be used — the `/` route serves `templates/index.html` via `FileResponse` instead. If you reinstall packages, force-reinstall Jinja2 so the pip copy shadows the system copy: `pip install --force-reinstall --break-system-packages jinja2`.

## Architecture

Single-file backend (`main.py`) + single-page frontend (`templates/index.html`). No build step, no database.

### Backend (`main.py`)

Three layers defined top-to-bottom:

1. **Analysis primitives** — pure functions, no I/O, no API key required:
   - `extract_video_id(url)` — regex against 5 YouTube URL patterns, returns 11-char video ID or `None`
   - `analyze_sentiment(text)` — substring match against `POSITIVE_WORDS` / `NEGATIVE_WORDS` sets, returns `"positive" | "negative" | "neutral"`
   - `extract_keywords(comments)` — tokenises Korean (≥2 chars) and English (≥3 chars), filters `STOPWORDS`, returns top-10 `Counter` entries

2. **Routes**:
   - `GET /` — serves `templates/index.html` via `FileResponse` (absolute path via `BASE_DIR`)
   - `POST /api/analyze` — single video: URL → video ID → YouTube API (videos + commentThreads) → analysis primitives → JSON
   - `GET /api/trending?region=KR&max_videos=20` — fetches `chart=mostPopular` list, loops over each video calling commentThreads, silently skips 403 (comments disabled), aggregates keyword counts and averages sentiment across all videos

   Both API routes validate URL/API-key first, then hit YouTube, then run analysis. `HttpError` from the Google client is caught and re-raised as `HTTPException`.

3. **Sentiment dictionaries** (`POSITIVE_WORDS`, `NEGATIVE_WORDS`, `STOPWORDS`) — plain Python sets at module scope. Extend these sets to improve analysis accuracy.

### Frontend (`templates/index.html`)

Self-contained SPA — Tailwind CSS CDN + Chart.js CDN, no build tooling.

**Two modes** toggled by `setMode('single' | 'trending')`:
- **Single** — URL input → `POST /api/analyze` → donut chart (`sDonutCanvas`) + keyword rank bars (`sKeywords`)
- **Trending** — region picker (KR/US/JP) → `GET /api/trending` → 4 stat cards + donut (`tDonutCanvas`) + horizontal bar chart (`tBarCanvas`) + ranked video list (`videoList`)

`renderDonut(canvasId, valId, labelId, legendId, sentiment)` is shared between both modes. Chart instances are stored in the `charts` object keyed by canvas ID and destroyed before re-render.

The video list in trending mode sorts analysed videos by `sentiment.positive` descending, appending disabled-comment videos at the bottom.

### YouTube API quota

`commentThreads().list` costs 1 unit. `videos().list` costs 1 unit. The trending endpoint calls both for up to 20 videos (~40 units total). Daily free quota is 10,000 units.
