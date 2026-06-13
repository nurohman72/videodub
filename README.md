# VideoDub

Ganti suara video dengan suara AI. Proses: upload video → transkrip otomatis (Whisper) → sunting teks → generate video baru dengan suara AI.

## Fitur

- Upload video (MP4, AVI, MOV, MKV, WEBM — maks 500 MB)
- Transkripsi otomatis bahasa Indonesia pakai **faster-whisper** (model `small`, VAD filter)
- Edit transkrip sebelum di-generate
- Text-to-Speech dengan **edge-tts**: 6 pilihan suara (pria/wanita, Indonesia/Jawa/Sunda)
- Preview suara sebelum generate (bisa dengar sample atau teks transkrip)
- Atur kecepatan baca (0.5x — 2.0x) untuk menyesuaikan durasi video
- Audio otomatis disesuaikan (video dipotong sesuai durasi suara)
- Download hasil dalam format MP4

## Tech Stack

| Komponen | Teknologi |
|----------|-----------|
| Framework | FastAPI + Uvicorn |
| Transkripsi | faster-whisper (model `small`, CPU int8, VAD filter) |
| TTS | edge-tts (6 suara: Ardi, Gadis, Dimas, Siti, Jajang, Tuti) |
| Audio/Video | FFmpeg |
| Frontend | HTML + CSS + Vanilla JS (single page) |

## Instalasi

### 1. Prasyarat

- Python 3.10+
- [FFmpeg](https://ffmpeg.org/) (harus terinstall di PATH)

### 2. Setup

```bash
# Clone / masuk ke direktori project
cd VideoDub

# Buat virtual environment (opsional)
python -m venv venv
.\venv\Scripts\activate   # Windows
source venv/bin/activate  # Linux/Mac

# Install dependencies
pip install -r requirements.txt
```

### 3. Jalankan

```bash
python app.py
```

Server berjalan di `http://127.0.0.1:8001`

> **Catatan**: Saat pertama kali jalan, Whisper akan mendownload model `small` (~4.6 GB sekali seumur hidup).

## API Endpoints

| Method | Endpoint | Deskripsi |
|--------|----------|-----------|
| GET | `/` | Halaman utama (frontend) |
| POST | `/api/transcribe` | Upload video → transkrip |
| POST | `/api/preview-voice` | Preview suara TTS |
| POST | `/api/generate` | Generate video dengan suara baru |
| GET | `/api/download/{filename}` | Download hasil video |

### `POST /api/transcribe`

**Body**: `multipart/form-data` — field `file` (video)

**Response**:
```json
{
  "task_id": "uuid",
  "segments": [{"start": 0.0, "end": 2.5, "text": "..."}],
  "text": "full transcript"
}
```

### `POST /api/preview-voice`

**Body**: `multipart/form-data` — field `voice` (wajib) + `text` (opsional, default sample text)

**Response**: File audio WAV

### `POST /api/generate`

**Body**: `multipart/form-data` — field:
- `task_id` — ID dari hasil transkrip
- `text` — transkrip yang sudah diedit
- `voice` — (opsional, default `id-ID-ArdiNeural`)
- `speed` — (opsional, default `1.0`, range 0.5—2.0)

**Response**:
```json
{
  "download_url": "/api/download/output.mp4"
}
```

## Alur Kerja

```
Upload Video → Ekstrak Audio (ffmpeg) → Transkrip (Whisper) → Edit Teks → Pilih Suara & Kecepatan → Preview → TTS (edge-tts) → Gabung Audio/Video (ffmpeg) → Download
```

## Struktur Project

```
VideoDub/
├── app.py              # FastAPI server (backend)
├── requirements.txt    # Dependencies
├── templates/
│   └── index.html      # Frontend (single page)
├── uploads/            # Video & audio sementara
└── outputs/            # Hasil akhir MP4
```
