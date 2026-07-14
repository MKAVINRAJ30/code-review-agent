FROM python:3.11-slim

# Install system dependencies needed by pylint/bandit
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (better Docker layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose the port Railway will use
EXPOSE 8000

# Start the FastAPI server
CMD ["python", "-X", "utf8", "run.py", "--host", "0.0.0.0", "--port", "8000"]
