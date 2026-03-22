FROM python:3.12-slim

# System deps needed for py-solc-x to download/run solc
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY verifier/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy the full project (contract source + verifier code + samples)
COPY contracts/ ./contracts/
COPY verifier/ ./verifier/
COPY samples/ ./samples/

WORKDIR /app/verifier

ENV PYTHONPATH=/app/verifier

ENTRYPOINT ["python", "main.py"]
