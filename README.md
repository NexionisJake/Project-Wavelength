# LLM Observability & Tracing Platform

An end-to-end telemetry, alerting, and cost-aggregation platform designed for modern AI applications. This stack provides sub-millisecond overhead tracking of LLM usage (OpenAI, Anthropic), with real-time anomaly detection and long-term analytical storage.

## The "Why": APM for Black-Box LLMs
As AI applications scale, developers face blind spots regarding cost, latency, and system reliability. Traditional APM tools fail to capture LLM-specific metrics like Time-To-First-Token (TTFT), token utilization ratios, and prompt drift. This platform solves that by auto-instrumenting SDKs and piping telemetry through a high-throughput, horizontally scalable data pipeline.

## Architecture Topology

```mermaid
graph TD
    A[Client App] -->|LLM SDK wrapper| B["OpenAI / Anthropic"]
    A -->|Async Kafka Producer| C["Kafka / Redpanda Broker"]
    
    C -->|Topic: llm.spans.raw| D[FastAPI Enrichment Worker]
    
    D <-->|"Deduplication & EWMA"| E[(Redis)]
    D -->|"S3 Upload (Prompts)"| F[("MinIO / S3")]
    D -->|Batch Insert| G[(ClickHouse)]
    
    E -->|Pub/Sub Anomalies| H[FastAPI SSE Endpoint]
    H -->|Server-Sent Events| I[Next.js Dashboard]
    G -->|Analytical Queries| I
```

## 5-Minute Quickstart

### 1. Start Infrastructure
Run the core services (Kafka, ClickHouse, Redis, MinIO) locally:
```bash
docker compose up -d
```

### 2. Run the Backend Collector
Start the FastAPI endpoint and background Kafka worker:
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Copy the env file
cp ../.env.example .env
# Start the server
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. Install the SDK & Seed Data
Instrument your Python app with zero code changes to your LLM logic:
```bash
cd sdk
pip install -e .
```
Run the provided integration test to seed trace data:
```python
from llm_observe import init, trace
from llm_observe.instrumentation import instrument_openai
import openai

init(project_id="my_demo", collector_endpoint="http://localhost:8000")
instrument_openai()

client = openai.Client()
with trace("my_first_trace"):
    client.chat.completions.create(
        model="gpt-4-turbo",
        messages=[{"role": "user", "content": "Hello!"}]
    )
```

### 4. Start the Dashboard
Visualize your traces and real-time alerts:
```bash
cd dashboard
npm install
npm run dev
# Open http://localhost:3000/cost
```

## Advanced Technical Deep-Dives

### 1. `quantilesMerge` in ClickHouse
To accurately calculate P50, P90, and P99 latencies over distributed datasets without loading everything into memory, we leverage ClickHouse's `quantilesMerge` aggregate function state. It maintains a memory-efficient summary of the distribution, allowing us to merge time-series buckets dynamically on read.

### 2. Exponentially Weighted Moving Average (EWMA)
Real-time anomalies are detected using an EWMA algorithm maintained in Redis. By calculating `EMA_new = α * value + (1 - α) * EMA_old` (with `α = 0.3`), the system quickly adapts to legitimate API degradation while smoothing out isolated latency spikes. 

### 3. Trace-ID Kafka Partitioning
To prevent race conditions where a child span is processed before its parent, the Kafka producer in the backend routes messages using the `trace_id` as the partition key. This guarantees strict FIFO processing order for all spans within the same trace context.
