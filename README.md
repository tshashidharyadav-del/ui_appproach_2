# PhotoShare — Flask Photo Sharing App

A full-stack photo sharing web app built with **Flask**, **Jinja**, **SQLite**, **Flask-Login**, **Flask-WTF (CSRF)**, **Pillow**, and **Gunicorn**.

## Features
- **Stage 1 — Setup & data model (`app/`)**
  - Application factory (`create_app`) with SQLAlchemy models for `users`, `photos`, and `comments`.
- **Stage 2 — Accounts (`app/routes/auth.py`)**
  - Register, login (username or email), and POST logout with hashed passwords (`werkzeug.security`) via **Flask-Login**.
  - Global **Flask-WTF** CSRF protection across every form and POST action.
  - Safe `next` redirect validation to prevent open redirects.
- **Stage 3 — Secure uploads (`app/images.py`)**
  - Enforces max upload size (`MAX_CONTENT_LENGTH`, default 5 MB) with a friendly 413 page.
  - Verifies uploaded files are real images with **Pillow** (`verify()` + full decode), checks format allowlist (`JPEG`, `PNG`, `WEBP`, `GIF`), blocks decompression bombs, applies EXIF orientation, and strips EXIF metadata on save.
  - Renames images server-side with unpredictable UUIDs and validates media route filenames to prevent path traversal.
  - Generates 600×600 thumbnails and supports optional bottom-right watermarking (`© username`).
- **Stage 4 — Gallery & profiles (`app/routes/main.py`, `app/routes/photos.py`)**
  - Paginated responsive grid gallery (`/`), photo detail page (`/photos/<id>`), and user profile pages (`/users/<username>`).
- **Stage 5 — Comments**
  - Logged-in users can add comments and delete only their own comments (`403` for unauthorized deletion).
- **Stage 6 — Testing & deployment**
  - Unit/integration tests in `tests/test_app.py` covering auth, CSRF, bad/oversized uploads, permissions, pagination, and XSS escaping.
  - Ready for Gunicorn deployment on **Render** (`wsgi.py`, `render.yaml`, `Dockerfile`).

## Local Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Run tests
python -m unittest discover -s tests -v

# Start development server
flask --app wsgi run --debug
```

## Deploy on Render (Persistent Storage)
1. Push this repository to GitHub/GitLab.
2. Create a new **Blueprint** on Render pointing to `render.yaml`.
3. Render automatically provisions a **persistent disk** at `/var/data` so your SQLite database (`/var/data/photo_app.db`), uploaded images (`/var/data/uploads`), and thumbnails (`/var/data/thumbnails`) are not wiped on redeploys.
   - For multi-instance scaling or serverless hosts without persistent disks, swap local file saving in `app/images.py` for object storage (e.g., S3 / Cloudflare R2 / Cloudinary) and point `DATABASE_URL` to managed PostgreSQL.
