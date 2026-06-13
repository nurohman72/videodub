# VideoDub — Project Context

## Overview
Ganti suara video dengan suara AI. Upload video → transkrip otomatis (Whisper) → sunting teks → pilih suara & kecepatan → generate video baru.

## Tech Stack
- **Backend**: FastAPI + Uvicorn (`app.py`, port 8001)
- **Transkripsi**: faster-whisper model `small` (multilingual, CPU int8, VAD filter)
- **TTS**: edge-tts (6 suara Indonesia: Ardi/Gadis/Dimas/Siti/Jajang/Tuti)
- **Audio/Video**: FFmpeg (via subprocess, bukan asyncio.create_subprocess_exec — crash di Windows)
- **Frontend**: Single page HTML+CSS+Vanilla JS (`templates/index.html`)

## Arsitektur Kunci

### API Endpoints
| Method | Path | Fungsi |
|--------|------|--------|
| GET | `/` | Halaman utama |
| POST | `/api/transcribe` | Upload video → transkripsi |
| POST | `/api/preview-voice` | Preview suara TTS (text opsional) |
| POST | `/api/generate` | Generate video dengan params (task_id, text, voice, speed) |
| GET | `/api/download/{filename}` | Download hasil MP4 |

### Alur Generate
1. Validasi video & text
2. Hapus file lama `{task_id}_*` dari `outputs/`
3. Generate TTS via edge-tts
4. Jika speed != 1.0, adjust audio dengan ffmpeg `atempo` filter
5. Gabung audio + video dengan ffmpeg (`-c:v copy -c:a aac`)
6. Return download_url dengan cache-busting timestamp

### Penanganan Error
- `_run_subprocess(cmd, label)` → raise `RuntimeError` (wrapper subprocess.run)
- Global exception handler → semua error return JSON, bukan HTML
- Frontend: try JSON.parse fallback ke text untuk error response

## Perubahan & Keputusan Penting

1. **Subprocess di Windows**: `asyncio.create_subprocess_exec` raise `NotImplementedError`. Solusi: pakai `subprocess.run` dalam `run_in_executor`. Fungsi `_run_subprocess` sebagai wrapper.

2. **FFmpeg tpad crash**: Filter `tpad` di versi ffmpeg tertentu crash (exit code 4294967274/-22). Solusi: tidak di-pad, video stream lebih pendek dari audio — player freeze di frame terakhir secara natural. Video di-`copy` (tidak di-re-encode) untuk hindari crash encoder.

3. **Edge-tts voice**: `id-ID-ArifNeural` sudah tidak ada, diganti `id-ID-ArdiNeural`.

4. **Whisper model**: Dari `base` upgrade ke `small` untuk akurasi lebih baik.

5. **Durasi WAV**: Pakai Python `wave` module (tidak perlu ffprobe) untuk file WAV.

## Fitur yang Ada
- [x] Upload video (MP4, AVI, MOV, MKV, WEBM — maks 500 MB)
- [x] Transkripsi otomatis (Whisper small, VAD filter, beam_size=10)
- [x] Edit transkrip
- [x] 6 pilihan suara TTS (dropdown)
- [x] Preview suara (bisa sample atau teks transkrip)
- [x] Atur kecepatan baca (slider 0.5x — 2.0x)
- [x] Output MP4 dengan audio baru
- [x] Cache busting & cleanup file lama tiap generate ulang

## Rencana / Diskusi Tersimpan
- **Multi-speaker dubbing**: Perlu pyannote-audio (diarization) + gender classification + per-speaker TTS. Belum diimplementasi — menunggu core flow stabil.
- **Translation**: googletrans vs argostranslate sudah dibahas. googletrans lebih praktis untuk teks pendek.
- **Bahasa sumber**: Whisper model `small` multilingual — tinggal ganti parameter `language` di transcribe atau auto-detect.

## Catatan
- Port: 8001
- FFmpeg harus di PATH
- Model Whisper `small` (~4.6 GB) didownload otomatis saat pertama jalan
- `uploads/` dan `outputs/` di .gitignore
