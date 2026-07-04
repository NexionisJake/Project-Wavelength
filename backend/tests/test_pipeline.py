import os
import json
import time
import uuid
import pytest
from fastapi.testclient import TestClient
import redis
import boto3
from botocore.client import Config
from clickhouse_driver import Client

# Set local test environment variables before imports
os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "127.0.0.1:9092"
os.environ["CLICKHOUSE_HOST"] = "127.0.0.1"
os.environ["REDIS_HOST"] = "127.0.0.1"
os.environ["MINIO_HOST"] = "127.0.0.1"

from app.main import app
import app.worker.enrichment as enrichment
from app.db.clickhouse import get_client as get_clickhouse_client

@pytest.fixture(scope="module", autouse=True)
def setup_services():
    """Load config and initialize local services connection before testing."""
    enrichment.load_pricing()
    enrichment.init_services()

def test_fastapi_collector_validation():
    """Verify that the FastAPI endpoint performs schema validation correctly."""
    with TestClient(app) as client:
        # Invalid span: missing trace_id
        response = client.post("/v1/spans", json=[{
            "span_id": str(uuid.uuid4()),
            "project_id": "test_proj",
            "model": "gpt-4-turbo",
            "endpoint": "openai",
            "request_type": "chat_completion",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "start_time": "2026-07-04T12:00:00Z",
            "end_time": "2026-07-04T12:00:01.000Z",
            "latency_ms": 1000,
            "status": "success"
        }])
        assert response.status_code == 422

        # Valid span payload
        span_id = str(uuid.uuid4())
        trace_id = str(uuid.uuid4())
        valid_payload = {
            "span_id": span_id,
            "trace_id": trace_id,
            "project_id": "test_proj",
            "model": "gpt-4-turbo",
            "endpoint": "openai",
            "request_type": "chat_completion",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "start_time": "2026-07-04T12:00:00Z",
            "end_time": "2026-07-04T12:00:01.000Z",
            "latency_ms": 1000,
            "status": "success",
            "prompt": "Tell me a joke.",
            "response": "Why did the chicken cross the road?",
            "attributes": {"temp": 0.5}
        }
        
        response = client.post("/v1/spans", json=[valid_payload])
        assert response.status_code == 202
        assert response.json()["status"] == "Accepted"

def test_enrichment_worker_flow():
    """Verify that process_span executes deduplication, MinIO offloading, pricing, and ClickHouse ingestion."""
    span_id = str(uuid.uuid4())
    trace_id = str(uuid.uuid4())
    
    raw_span = {
        "span_id": span_id,
        "trace_id": trace_id,
        "project_id": "integration_test_proj",
        "model": "gpt-4-turbo",
        "endpoint": "openai",
        "request_type": "chat_completion",
        "prompt_tokens": 200,
        "completion_tokens": 100,
        "total_tokens": 300,
        "start_time": "2026-07-04T12:30:00Z",
        "end_time": "2026-07-04T12:30:01.500Z",
        "latency_ms": 1500,
        "status": "success",
        "prompt": "Who wrote Hamlet?",
        "response": "William Shakespeare wrote Hamlet.",
        "attributes": {"temperature": 0.7}
    }

    # Run Enrichment flow
    enrichment.process_span(raw_span)

    # 1. Verify MinIO prompt/response txt files exist
    bucket = os.getenv("MINIO_BUCKET", "observability-payloads")
    prompt_obj = enrichment.s3_client.get_object(Bucket=bucket, Key=f"prompts/{span_id}.txt")
    response_obj = enrichment.s3_client.get_object(Bucket=bucket, Key=f"responses/{span_id}.txt")
    
    assert prompt_obj["Body"].read().decode('utf-8') == "Who wrote Hamlet?"
    assert response_obj["Body"].read().decode('utf-8') == "William Shakespeare wrote Hamlet."

    # 2. Verify Cost Calculation (gpt-4-turbo: 200*10/M + 100*30/M = 0.0050 USD)
    assert raw_span["cost_usd"] == pytest.approx(0.0050)

    # 3. Verify Redis processed key is stored
    assert enrichment.redis_client.get(f"span:processed:{span_id}") == "1"

    # 4. Verify ClickHouse structured metadata record
    clickhouse_client = get_clickhouse_client()
    rows = clickhouse_client.execute(
        "SELECT span_id, cost_usd, prompt_text_ref, response_text_ref FROM spans WHERE span_id = %(sid)s",
        {"sid": span_id}
    )
    assert len(rows) == 1
    ch_span_id, ch_cost, ch_prompt_ref, ch_response_ref = rows[0]
    assert ch_span_id == span_id
    assert ch_cost == pytest.approx(0.0050)
    assert ch_prompt_ref == f"minio://{bucket}/prompts/{span_id}.txt"
    assert ch_response_ref == f"minio://{bucket}/responses/{span_id}.txt"

def test_anomaly_detection_latency_spike():
    """Verify that a metric spike published to anomalies pubsub topic when > 2.0x EWMA baseline."""
    project_id = "anomaly_project"
    model = "anomaly-model"
    latency_key = f"ewma:latency:{project_id}:{model}"
    
    # Establish baseline of 500ms in Redis
    enrichment.redis_client.delete(latency_key)
    enrichment.redis_client.set(latency_key, "500.0")

    # Subscribe to Redis Pub/Sub anomalies topic
    pubsub = enrichment.redis_client.pubsub()
    pubsub.subscribe("anomalies")
    time.sleep(0.05)  # Allow subscription to settle

    # Process span payload with a latency spike of 1500ms (> 2.0x baseline)
    span_id = str(uuid.uuid4())
    spike_span = {
        "span_id": span_id,
        "trace_id": str(uuid.uuid4()),
        "project_id": project_id,
        "model": model,
        "endpoint": "openai",
        "request_type": "chat_completion",
        "prompt_tokens": 10,
        "completion_tokens": 10,
        "total_tokens": 20,
        "start_time": "2026-07-04T13:00:00Z",
        "end_time": "2026-07-04T13:00:01.500Z",
        "latency_ms": 1500,
        "status": "success",
        "prompt": "Ping",
        "response": "Pong",
        "attributes": {}
    }

    enrichment.process_span(spike_span)

    # Verify pubsub message
    msg = pubsub.get_message(timeout=1.0)
    if msg and msg['type'] == 'subscribe':
        msg = pubsub.get_message(timeout=1.0)
        
    assert msg is not None
    assert msg["channel"] == "anomalies"
    
    event_data = json.loads(msg["data"])
    assert event_data["span_id"] == span_id
    assert event_data["metric"] == "latency"
    assert event_data["value"] == 1500
    assert event_data["baseline"] == 500.0
