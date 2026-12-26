# YouTube Converter

A desktop app for Windows that converts YouTube videos to **MP3** (audio) or
**MP4** (video) locally, using [yt-dlp](https://github.com/yt-dlp/yt-dlp) and
FFmpeg — no account, no uploads, files stay on your machine.

`Python 3.11+` · `CustomTkinter` · `yt-dlp` · `FFmpeg` · `Node.js / Deno`

## Features

- Paste a URL and preview the video (thumbnail, title, uploader, duration)
- **MP3** at 128 / 192 / 256 / 320 kbps, with optional embedded metadata and cover art
- **MP4** at the best available quality, or a specific height from the video's
  actual formats, with optional H.264/AAC preference and embedded metadata
- Live progress (percent, speed, ETA), stage labels, and cancellation
- Choose your own output folder — finished files are moved there automatically
- Dark / light theme toggle
- Startup health check for FFmpeg, FFprobe, and the JS runtime, with friendly
  error messages (private/deleted videos, live streams, bot detection, …)
- Also ships as a single-file, windowed `.exe` — no console window

Supported URL formats: `youtube.com/watch?v=…`, `youtu.be/…`,
`/shorts/…`, `/live/…`, `/embed/…`, and `music.youtube.com/watch?v=…`.

## Prerequisites

| Requirement | Why | Minimum |
|---|---|---|
| Python | Runs the app | 3.11+ |
| FFmpeg + FFprobe | Audio extraction, merging, metadata/thumbnail embedding | any recent build on your `PATH` |
| Node.js **or** Deno | JavaScript runtime required by yt-dlp for YouTube | Node 22+ / Deno 2.3+ |

## Quick start

### Windows (PowerShell)

```powershell
# 1. Install FFmpeg and Node.js LTS via winget
winget install --source winget --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
winget install --source winget --id OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements
```

> Open a **new terminal** after installing — winget updates your `PATH`, which
> already-open terminals don't pick up.

```powershell
# 2. Create a virtual environment and install dependencies
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Run the app
python gui.py
```

<details>
<summary>macOS / Linux</summary>

```bash
# macOS (Homebrew)
brew install ffmpeg node

# Linux (Debian/Ubuntu) — make sure Node is 22+
sudo apt update && sudo apt install -y ffmpeg nodejs

# Then, on both:
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 gui.py
```

</details>

## Usage

1. Paste a YouTube URL (or use **Paste** to grab it from the clipboard) and
   click **Fetch Video Info**.
2. Check the preview, then pick **MP3** or **MP4** and a quality.
3. Optionally toggle metadata / cover-art embedding (MP3) or H.264 preference
   (MP4), and choose the output folder.
4. Click **Start Conversion**, watch progress, and use **Cancel** anytime.
5. When it finishes, the file is saved to your output folder — **Open Folder**
   jumps straight to it.

## Configuration

Settings are optional. Copy `.env.example` to `.env` in the project root and
edit as needed:

```powershell
Copy-Item .env.example .env   # Windows
# cp .env.example .env        # macOS/Linux
```

| Variable | Default | Description |
|---|---|---|
| `TEMP_DIR` | `./tmp_jobs` | Working directory for downloads/conversions |
| `MAX_DURATION_SECONDS` | `7200` | Reject videos longer than this |
| `MAX_FILESIZE_MB` | `1024` | Reject output larger than this |
| `FFMPEG_LOCATION` | *(empty)* | Path to the FFmpeg executable, or the folder containing `ffmpeg`/`ffprobe`, if not on `PATH` |
| `YTDLP_JS_RUNTIME` | `auto` | `auto` (prefer Deno, fall back to Node), `node`, or `deno` |
| `YTDLP_JS_RUNTIME_PATH` | *(empty)* | Explicit path to the Node/Deno binary |
| `YTDLP_COOKIES_FILE` | *(empty)* | Path to a Netscape-format `cookies.txt` (helps with bot checks / restricted videos) |

Rate limiting, job TTL, and server (`HOST`/`PORT`) variables for the optional
web version are also documented in [`.env.example`](.env.example).

## Building the executable (Windows)

The repo includes a PyInstaller spec that builds a **single-file, windowed**
executable — double-click to run, no console/cmd window:

```powershell
pip install pyinstaller
python -m PyInstaller --clean --noconfirm YouTubeConverter.spec
```

Output: `dist\YouTubeConverter.exe`

Notes:

- The **target PC still needs FFmpeg/FFprobe and Node.js (or Deno) on its
  `PATH`** — they are not bundled into the exe. Without them the app opens and
  shows a “Missing Deps” badge.
- First launch takes a few seconds while the one-file exe unpacks itself.
  That's normal.

## Optional: web version

The repo also contains a FastAPI backend with a small web UI
(`app/main.py` + `app/static/`). It needs two extra packages that aren't in
`requirements.txt`:

```bash
pip install fastapi uvicorn
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>. The desktop app (`gui.py`) is the primary
entry point and doesn't need these.

## Project structure

```
gui.py                    Desktop app (CustomTkinter)
YouTubeConverter.spec     PyInstaller spec (single-file, windowed .exe)
.env.example              Example configuration
requirements.txt          Python dependencies

app/
  downloader.py           yt-dlp integration (info fetch, conversion jobs)
  dependencies.py         Checks for FFmpeg/FFprobe/JS runtime
  jobs.py                 Job records and thread-safe job store
  validators.py           YouTube URL validation, filename sanitizing
  config.py               Settings (pydantic-settings, reads .env)
  main.py                 Optional FastAPI web version
  static/                 Web UI assets
```

## Troubleshooting

- **“Missing Deps” badge on startup** — FFmpeg, FFprobe, or a JS runtime
  wasn't found. Install them (see Prerequisites), open a *new* terminal so
  `PATH` refreshes, or set `FFMPEG_LOCATION` / `YTDLP_JS_RUNTIME_PATH` in
  `.env`.
- **403 / 429 / “not a bot” errors** — YouTube is rate-limiting or bot-checking
  requests. Wait and retry, or export a `cookies.txt` from your browser and
  point `YTDLP_COOKIES_FILE` at it.
- **JS runtime errors** — yt-dlp needs Node 22+ or Deno 2.3+. Check
  `node --version` (or `deno --version`) in a terminal.
- **“Video duration exceeds…”** — raise `MAX_DURATION_SECONDS` in `.env`.
- **Exe closes immediately / no window** — run `python gui.py` from a terminal
  to see the traceback, and check FFmpeg/Node are installed (the exe itself
  has no console to print errors to).

## License

MIT
