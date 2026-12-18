FROM python:3.14-slim

WORKDIR /app

# Install uv for fast, reproducible builds
RUN pip install --no-cache-dir uv

# Copy dependency definitions first for layer caching
COPY pyproject.toml uv.lock .env.example ./
RUN uv sync --frozen --no-dev

# Copy application source
COPY . .

# Expose service port
EXPOSE 8000

# Production entrypoint
CMD ["uv", "run", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-reload"]
