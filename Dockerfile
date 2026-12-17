# Image du chat Youpii. Construite et lancée par docker-compose.yml (voir README, « Docker »).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YOUPII_VERSIONS_DIR=/donnees/versions \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

# Navigateur pour photographier le site exemple du client (Youpii en copie mieux le style).
# Ajoute environ 400 Mo. Pour s'en passer : docker compose build --build-arg CAPTURES=0
ARG CAPTURES=1
RUN if [ "$CAPTURES" = "1" ]; then \
      ( pip install "playwright>=1.45" && playwright install --with-deps chromium \
        && chmod -R a+rX /opt/playwright ) \
      || (echo "Captures d'écran indisponibles : Youpii lira seulement le code du site exemple." \
          && (pip uninstall -y playwright || true)); \
      rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app
COPY pyproject.toml README.md ./
COPY youpii ./youpii
RUN pip install . && rm -rf /app/*

# Utilisateur sans droits ; /donnees est le volume des sites générés.
RUN useradd --system --uid 10001 --home-dir /donnees youpii \
    && mkdir -p /donnees/versions && chown -R youpii /donnees
USER youpii
WORKDIR /donnees
VOLUME ["/donnees"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/config', timeout=4)"
CMD ["youpii", "web", "--hote", "127.0.0.1", "--port", "8000"]
