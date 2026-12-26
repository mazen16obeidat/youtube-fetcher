FROM python:3.11-slim

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONFAVORABLE__ENV=production \
    HOST=0.0.0.0 \
    PORT=8000 \
    TEMP_DIR=/tmp_jobs \
    YTDLP_JS_RUNTIME=node

WORKDIR /app

# Install system dependencies
# We need ffmpeg, curl for the JS runtime installation, and ca-certificates
RUN apt-get update && apt-get install -y \
    ffmpeg \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Node.js 22 LTS (LTS for Node.js is currently 22)
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user and set up directory
RUN useradd -m -u 1000 appuser && \
    mkdir -p /tmp_jobs && \
    chown -R appuser:appuser /app /tmp_jobs
USER appuser

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -U -r requirements.txt

# Copy application code
COPY app/ ./app/

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
