# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# ---- frontend build -------------------------------------------------------
FROM node:22-bookworm-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY frontend/ ./
RUN npm run build

# ---- runtime ----------------------------------------------------------------
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# defaults for a plain `docker run`: pictures in /photos, runtime data in /data
ENV KS_MODE=all KS_LIBRARY_ROOT=/photos KS_DATA_DIR=/data
RUN apt-get update \
 && apt-get install -y --no-install-recommends libimage-exiftool-perl openssh-client ffmpeg \
    tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/koalasift ./koalasift
COPY VERSION ./VERSION
COPY docker/entrypoint.py /entrypoint.py
COPY --from=frontend /fe/dist /app/frontend
LABEL org.opencontainers.image.title="KoalaSift" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.koalasift.project="koalasift"
ENTRYPOINT ["python", "/entrypoint.py"]
# "auto": KS_MODE decides - all (default: web app + worker in this container), app or worker.
# X-Forwarded-* is trusted only from KS_TRUSTED_PROXIES (off when empty), see koalasift/serve.py
EXPOSE 8765
VOLUME ["/data"]
CMD ["auto"]
