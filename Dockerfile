FROM python:3.14.7-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN uv pip install --system --no-cache -r requirements.txt

COPY reelscout ./reelscout

# The container runs as the host user (see compose.yaml), so every writable
# location must be outside /root.
ENV PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib \
    HF_HOME=/hf \
    REELSCOUT_ENV_FILE=/nonexistent

EXPOSE 8000
ENTRYPOINT ["python", "-m", "reelscout.cli"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
