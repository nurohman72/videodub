import os
import json
import time
import uuid
import asyncio
import subprocess
import logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

UPLOAD_DIR = Path("uploads")
OUTPUT_DIR = Path("outputs")
MAX_FILE_SIZE = 500 * 1024 * 1024
ALLOWED_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

executor = ThreadPoolExecutor(max_workers=2)

app = FastAPI(title="VideoDub")


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    logger.error(f"Unhandled error: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"detail": f"Internal Server Error: {str(exc)}"})


_whisper_model = None


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel

        logger.info("Loading Whisper model (small, ~4.6GB)...")
        _whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
        logger.info("Whisper model loaded")
    return _whisper_model


# ─── Startup ──────────────────────────────────────────────

@app.on_event("startup")
async def startup():
    logger.info("Starting VideoDub...")
    asyncio.create_task(_preload_whisper())
    logger.info(f"Uploads: {UPLOAD_DIR.resolve()}, Outputs: {OUTPUT_DIR.resolve()}")


async def _preload_whisper():
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(executor, _get_whisper_model)
        logger.info("Whisper model ready")
    except Exception as e:
        logger.warning(f"Whisper preload failed: {e}")


# ─── Routes ──────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = Path(__file__).parent / "templates" / "index.html"
    return html_path.read_text(encoding="utf-8")


@app.post("/api/transcribe")
async def transcribe(file: UploadFile = File(...)):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Format {ext} tidak didukung. Gunakan: {', '.join(ALLOWED_EXTENSIONS)}")

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(400, "File terlalu besar. Maksimal 500 MB")

    task_id = str(uuid.uuid4())
    video_path = UPLOAD_DIR / f"{task_id}_input{ext}"
    video_path.write_bytes(content)
    logger.info(f"Saved: {video_path} ({len(content)} bytes)")

    audio_path = UPLOAD_DIR / f"{task_id}_audio.wav"
    try:
        await _extract_audio(str(video_path), str(audio_path))
    except RuntimeError as e:
        logger.error(f"Extract audio failed: {e}")
        raise HTTPException(500, f"Gagal mengekstrak audio: {e}")
    except FileNotFoundError:
        raise HTTPException(500, "ffmpeg tidak ditemukan. Pastikan ffmpeg terinstall")

    logger.info("Starting transcription...")
    try:
        segments, full_text = await _transcribe(str(audio_path))
    except Exception as e:
        logger.error(f"Transcription failed: {e}")
        raise HTTPException(500, f"Gagal mentranskrip audio: {str(e)}")

    segments_data = [
        {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
        for s in segments
    ]
    logger.info(f"Transcription done: {len(segments_data)} segments")

    return {"task_id": task_id, "segments": segments_data, "text": full_text.strip()}


VOICES = {
    "id-ID-ArdiNeural": "🇮🇩 Ardi (Pria)",
    "id-ID-GadisNeural": "🇮🇩 Gadis (Wanita)",
    "jv-ID-DimasNeural": "🇮🇩 Dimas (Pria, Jawa)",
    "jv-ID-SitiNeural": "🇮🇩 Siti (Wanita, Jawa)",
    "su-ID-JajangNeural": "🇮🇩 Jajang (Pria, Sunda)",
    "su-ID-TutiNeural": "🇮🇩 Tuti (Wanita, Sunda)",
}


@app.post("/api/preview-voice")
async def preview_voice(voice: str = Form(...), text: str = Form("Halo, saya adalah suara AI. Bagaimana menurut anda suara saya?")):
    if voice not in VOICES:
        raise HTTPException(400, f"Suara '{voice}' tidak tersedia")

    preview_path = UPLOAD_DIR / f"preview_{voice}.wav"
    try:
        await _generate_tts(text.strip(), voice, str(preview_path))
    except Exception as e:
        logger.error(f"Preview TTS failed: {e}")
        raise HTTPException(500, f"Gagal menghasilkan preview suara: {str(e)}")

    return FileResponse(str(preview_path), media_type="audio/wav", filename=f"preview_{voice}.wav")


@app.post("/api/generate")
async def generate(task_id: str = Form(...), text: str = Form(...), voice: str = Form("id-ID-ArdiNeural"), speed: float = Form(1.0)):
    video_path = None
    for f in UPLOAD_DIR.iterdir():
        if f.stem == f"{task_id}_input" and f.suffix in ALLOWED_EXTENSIONS:
            video_path = f
            break

    if video_path is None or not video_path.exists():
        raise HTTPException(404, "Video tidak ditemukan. Silakan upload ulang.")

    if not text.strip():
        raise HTTPException(400, "Teks tidak boleh kosong")

    if voice not in VOICES:
        raise HTTPException(400, f"Suara '{voice}' tidak tersedia")

    if speed < 0.5 or speed > 2.0:
        raise HTTPException(400, "Kecepatan harus antara 0.5 hingga 2.0")

    loop = asyncio.get_running_loop()

    for old_file in OUTPUT_DIR.glob(f"{task_id}_*"):
        old_file.unlink(missing_ok=True)
        logger.info(f"Cleaned: {old_file.name}")

    tts_path = OUTPUT_DIR / f"{task_id}_tts.wav"
    logger.info(f"Starting TTS with voice {voice}...")
    try:
        await _generate_tts(text.strip(), voice, str(tts_path))
    except Exception as e:
        logger.error(f"TTS failed: {e}")
        raise HTTPException(500, f"Gagal menghasilkan suara: {str(e)}")

    if speed != 1.0:
        speed_path = OUTPUT_DIR / f"{task_id}_tts_speed.wav"
        filters = []
        s = speed
        while s > 2.0:
            filters.append("atempo=2.0")
            s /= 2.0
        while s < 0.5:
            filters.append("atempo=0.5")
            s /= 0.5
        filters.append(f"atempo={s:.2f}")
        filter_str = ",".join(filters)
        cmd = ["ffmpeg", "-i", str(tts_path), "-filter:a", filter_str, "-y", str(speed_path)]
        await loop.run_in_executor(executor, _run_subprocess, cmd, "speed_adjust")
        tts_path = speed_path

    output_path = OUTPUT_DIR / f"{task_id}_output.mp4"

    video_size = video_path.stat().st_size
    tts_size = tts_path.stat().st_size if tts_path.exists() else 0
    logger.info(f"Video size: {video_size}, TTS size: {tts_size}")
    if tts_size == 0:
        raise HTTPException(500, "File suara hasil TTS kosong. Coba lagi.")

    try:
        await _replace_audio(str(video_path), str(tts_path), str(output_path))
    except Exception as e:
        logger.error(f"Replace audio error: {e}")
        raise HTTPException(500, f"Gagal memproses video: {str(e)[:500]}")

    logger.info(f"Output video: {output_path}")
    ts = int(time.time() * 1000)
    return {"download_url": f"/api/download/{output_path.name}?_={ts}"}


@app.get("/api/download/{filename}")
async def download(filename: str):
    file_path = OUTPUT_DIR / filename
    if not file_path.exists():
        raise HTTPException(404, "File tidak ditemukan")
    return FileResponse(str(file_path), media_type="video/mp4", filename=filename)


# ─── Internal Functions ──────────────────────────────────

def _run_subprocess(cmd: list, label: str = ""):
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace")[:1000] if proc.stderr else ""
        logger.error(f"{label} exit {proc.returncode}\n  cmd: {' '.join(cmd)}\n  stderr: {stderr}")
        raise RuntimeError(f"{label} gagal (exit {proc.returncode}): {stderr[:300]}")
    return proc


async def _extract_audio(video_path: str, audio_path: str):
    cmd = [
        "ffmpeg", "-i", video_path,
        "-vn", "-acodec", "pcm_s16le",
        "-ar", "16000", "-ac", "1",
        "-y", audio_path,
    ]
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(executor, _run_subprocess, cmd, "extract_audio")




async def _extract_audio(video_path: str, audio_path: str):
    cmd = [
        "ffmpeg", "-i", video_path,
        "-vn", "-acodec", "pcm_s16le",
        "-ar", "16000", "-ac", "1",
        "-y", audio_path,
    ]
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(executor, _run_subprocess, cmd, "replace_audio")


async def _transcribe(audio_path: str):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(executor, _transcribe_sync, audio_path)


def _transcribe_sync(audio_path: str):
    model = _get_whisper_model()
    segments, _ = model.transcribe(
        audio_path,
        language="id",
        beam_size=10,
        condition_on_previous_text=True,
        vad_filter=True,
    )
    seg_list = list(segments)
    full_text = " ".join(s.text.strip() for s in seg_list)
    return seg_list, full_text


async def _generate_tts(text: str, voice: str, output_path: str):
    import edge_tts

    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)


def _get_duration_sync(file_path: str) -> float:
    if file_path.endswith(".wav"):
        import wave
        try:
            with wave.open(file_path, "r") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                return frames / rate if rate > 0 else 0.0
        except Exception as e:
            logger.warning(f"wave failed for {file_path}: {e}, fallback to ffprobe")

    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json", file_path,
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace")[:200] if proc.stderr else ""
        raise RuntimeError(f"ffprobe gagal (exit {proc.returncode}): {stderr}")
    data = json.loads(proc.stdout.decode())
    return float(data["format"]["duration"])


async def _get_duration(file_path: str) -> float:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(executor, _get_duration_sync, file_path)


async def _replace_audio(video_path: str, audio_path: str, output_path: str):
    audio_dur = await _get_duration(audio_path)
    video_dur = await _get_duration(video_path)
    loop = asyncio.get_running_loop()

    cmd = [
        "ffmpeg", "-i", video_path, "-i", audio_path,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-y", output_path,
    ]
    if audio_dur < video_dur:
        cmd.insert(-1, "-t")
        cmd.insert(-1, str(audio_dur))

    await loop.run_in_executor(executor, _run_subprocess, cmd, "replace_audio")


# ─── Entry ────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=8001, reload=True)
