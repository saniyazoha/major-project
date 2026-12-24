# Production Dockerfile for Lect-AI on Hugging Face Spaces (Docker SDK)
# Built from repository root context for direct Hugging Face monorepo integration
FROM python:3.11-slim

# Prevent interactive prompts and Python output buffering
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=7860

# Install required system packages:
# - ffmpeg (and ffprobe) for audio duration probing and 170-second chunking
# - curl for container health check probing
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces mandates running with UID 1000 (non-root)
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH

WORKDIR $HOME/app

# Pre-install CPU-only PyTorch to avoid massive CUDA wheel overhead (~2GB savings),
# then install backend requirements using layer caching
COPY --chown=user:user backend/requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt

# Copy backend application source code into app working directory
COPY --chown=user:user backend/ .

# Hugging Face Spaces default HTTP port
EXPOSE 7860

# Start FastAPI application using single worker to guarantee in-memory coordinator isolation
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
