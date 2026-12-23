# Backend SmartGED — FastAPI + OCR local (Tesseract fra + eng).
#
# Contexte de build : racine du dépôt (le pyproject.toml est à la racine
# et le package Python « app » vit dans backend/). Le service backend du
# docker-compose.yml déclare donc `context: .` et `dockerfile: backend/Dockerfile`.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv/smartged

# Tesseract OCR + langues française et anglaise (extraction PDF/Word/
# Excel/PowerPoint/images via les dépendances Python du pyproject).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-fra \
        tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# Projet installé depuis le pyproject à la racine (package « app »).
COPY pyproject.toml README.md ./
COPY backend ./backend
RUN pip install .

# Utilisateur non-root (aucune écriture applicative hors /tmp et GridFS).
# WORKDIR backend/ : « python -m scripts.create_admin » y trouve le
# package scripts/ copié avec les sources (commande documentée).
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /srv/smartged
WORKDIR /srv/smartged/backend
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=6 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
