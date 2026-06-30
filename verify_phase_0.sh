#!/usr/bin/env bash
set -e

echo "=== LLM Observability Platform: Phase 0 Verification ==="

# 1. Environment file setup
if [ ! -f .env ]; then
  echo "Creating .env from .env.example..."
  cp .env.example .env
fi

# 2. Start services
echo "Starting Docker Compose services..."
docker compose up -d

# 3. Wait for services to be ready
echo "Waiting for services to become healthy..."

wait_for_port() {
  local port=$1
  local name=$2
  local retries=15
  echo -n "Waiting for $name on port $port..."
  for i in $(seq 1 $retries); do
    if python3 -c "import socket; s = socket.socket(); s.settimeout(1); s.connect(('127.0.0.1', $port))" >/dev/null 2>&1; then
      echo " OK!"
      return 0
    fi
    echo -n "."
    sleep 2
  done
  echo " Failed to connect to $name on port $port"
  return 1
}

wait_for_port 9092 "Redpanda"
wait_for_port 8123 "ClickHouse HTTP"
wait_for_port 6379 "Redis"
wait_for_port 9000 "MinIO API"

# 4. Set up python virtual environment and run validation tests
echo "Setting up Python virtual environment..."
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi

source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt

echo "Running Pydantic Span validation tests..."
export PYTHONPATH=$PYTHONPATH:.
pytest backend/tests/test_schema.py

echo "=== Verification Complete: Phase 0 is GREEN! ==="
