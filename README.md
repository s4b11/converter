# Converter

Converter is a self-hosted, password-protected web app for converting files right in your browser. You can drop in a batch of images, documents, audio files, or structured data files, pick what format each one should become, convert them all at once, and download the results.

It is built with a **FastAPI** backend and a **React (TypeScript + Vite)** frontend, and is designed to run either locally on your own machine or serverless in the cloud on **Modal** with **Cloudflare R2** storage.

## What you can convert

Any format converts to any other format within the same category:

| Category | Supported formats |
|---|---|
| **Images** | JPG, JPEG, PNG, WEBP, SVG, ICO, GIF, HEIC, AVIF |
| **Documents** | PDF, DOCX, XLSX |
| **Audio** | MP3, WAV, OGG, M4A, OPUS, AAC |
| **Data** | JSON, BSON, CSV, XML |

## Highlights

- **Built for large files (up to 2 GB per file):** Your browser uploads files directly to Cloudflare R2 using temporary signed links, so huge files never bottleneck the API server.
- **Low memory footprint:** Data conversions stream one record at a time (`ijson`, `csv`, incremental XML, `bson.decode_file_iter`), audio uses FFmpeg directly, and image decoding is capped at 120 megapixels.
- **Batch friendly:** Upload up to 100 files at once, track progress per file, filter or sort the list, and download results individually or together. One bad file never stops the rest of the batch.
- **30-day login + sign out everywhere:** Once signed in, your session stays active for 30 days. You can also sign out of all browsers and devices at any time from the header menu.
- **Automatic cleanup:** Uploaded inputs and converted files expire after 10 days (or immediately when you click **Clear all**).
- **Light and dark mode:** Clean, responsive UI with keyboard shortcuts (`/` to search).

## How it works

1. You sign in with your password (`POST /api/login`) and receive a signed token valid for 30 days.
2. When you click **Convert**, the backend validates your files and returns short-lived signed upload URLs (`POST /api/jobs`).
3. Your browser uploads up to 3 files at a time directly to object storage (Cloudflare R2 in production, or local disk in development).
4. `POST /api/jobs/{id}/start` sends each file to an independent background worker—on Modal, each file runs in its own container; locally, a spawned process pool handles them.
5. The UI checks progress until each file finishes and gives you a temporary signed download link.

Because job state and session revocation are saved in object storage (`jobs/` and `auth/session.json`), no separate database is needed and multiple serverless containers stay in sync.

## Running locally

### Prerequisites
- **Python 3.13+**
- **Node.js 20+**
- **FFmpeg** (only needed for audio conversions)
- **LibreOffice (`soffice`)** (only needed for `DOCX` / `XLSX` → `PDF`)

### 1. Start the backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env   # set APP_PASSWORD; leave R2_* empty to store files on local disk
.\.venv\Scripts\python.exe -m app serve
```

On macOS/Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python` and `copy` with `cp`. The API starts on `http://127.0.0.1:8000`.

### 2. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (Vite automatically forwards `/api` requests to the backend).

To build the frontend and let FastAPI serve everything on `http://127.0.0.1:8000`:

```bash
cd frontend && npm run build
```

### Running tests and checks

```bash
# Backend tests
cd backend && pytest

# Frontend lint & build
cd frontend && npm run lint && npm run build
```

## Deploying to Modal + Cloudflare R2

1. **Create an R2 bucket** in Cloudflare and generate an R2 API token with **Admin Read & Write** (needed for the one-time setup script) or **Object Read & Write** (if you configure CORS and lifecycle rules in the Cloudflare dashboard).
2. **Create your Modal secret** (set a long random `SESSION_SECRET` and your R2 endpoint `https://<account-id>.r2.cloudflarestorage.com`):
   ```bash
   modal secret create converter-secrets \
     APP_PASSWORD="your-password" \
     SESSION_SECRET="a-long-random-secret" \
     R2_ENDPOINT_URL="https://<account-id>.r2.cloudflarestorage.com" \
     R2_ACCESS_KEY_ID="..." \
     R2_SECRET_ACCESS_KEY="..." \
     R2_BUCKET="converter"
   ```
3. **Build the UI and deploy:**
   ```bash
   cd frontend && npm ci && npm run build
   cd ../backend && pip install modal && modal setup && modal deploy modal_app.py
   ```
4. **Configure R2 CORS and 10-day auto-delete rules** for your deployed URL (set the `R2_*` variables in `backend/.env` first):
   ```bash
   cd backend
   python ../scripts/r2_setup.py --origin https://<your-workspace>--converter.us-east.modal.run
   ```

## CI/CD (GitHub Actions)

The workflow in [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml) runs automatically on every push and pull request to `main`:

- **Backend job:** Installs system codecs (`ffmpeg`, `libheif1`, `libcairo2`) and runs `pytest`.
- **Frontend job:** Runs `oxlint`, TypeScript typechecking, and `vite build`.
- **Deploy job (on `main`):** Automatically deploys to Modal when `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` are added under **Settings → Secrets and variables → Actions**. If those secrets are not set, CI still passes and skips deployment cleanly.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `APP_PASSWORD` | *(required)* | Password required to sign in |
| `SESSION_SECRET` | Derived from `APP_PASSWORD` | Secret used to sign login tokens and local links (always set explicitly in production) |
| `TOKEN_TTL_SECONDS` | `2592000` (30 days) | How long a sign-in token stays valid |
| `R2_ENDPOINT_URL` | — | Cloudflare R2 S3 endpoint (`https://<account-id>.r2.cloudflarestorage.com`) |
| `R2_ACCESS_KEY_ID` | — | R2 access key ID |
| `R2_SECRET_ACCESS_KEY` | — | R2 secret access key |
| `R2_BUCKET` | — | R2 bucket name (leave empty locally to use disk storage) |
| `MAX_UPLOAD_MB` | `2048` | Maximum file size in MB |
| `MAX_FILES_PER_JOB` | `100` | Maximum files per batch |
| `RETENTION_DAYS` | `10` | Days before uploaded and converted files are deleted |
| `WORKERS` | CPU-based | Local worker process count |
| `MAX_TASKS_PER_CHILD` | `10` | Recycle local worker processes after N files to free memory |
| `STALE_ITEM_SECONDS` | `7200` | Time after which a silent worker is marked failed |

## Good to know

- **SVG output** wraps the raster image inside an SVG container rather than vector tracing.
- **PDF → XLSX / DOCX** extracts text and tables from digital PDFs; scanned PDFs require OCR, which is not included.
- **Auth & throttling** uses a single shared password and per-process failed-login throttling; pair with Cloudflare/Modal rate limits if exposing publicly.
