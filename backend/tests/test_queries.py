import os
import uuid
import time
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient

os.environ["CLICKHOUSE_HOST"] = "127.0.0.1"

from app.main import app
from app.db.clickhouse import init_db, insert_spans, get_client

@pytest.fixture(scope="module", autouse=True)
def setup_db():
    init_db()
    client = get_client()
    try:
        # Avoid data bleeding between test runs
        client.execute("TRUNCATE TABLE IF EXISTS observability.spans")
        client.execute("TRUNCATE TABLE IF EXISTS observability.hourly_cost_by_model")
        client.execute("TRUNCATE TABLE IF EXISTS observability.daily_latency_aggregates")
    except Exception:
        pass

def test_query_endpoints():
    client = TestClient(app)
    
    project_id = "test_queries_proj"
    trace_id = str(uuid.uuid4())
    
    now = datetime.now(timezone.utc)
    
    spans = [
        {
            "span_id": str(uuid.uuid4()),
            "trace_id": trace_id,
            "parent_span_id": None,
            "project_id": project_id,
            "model": "gpt-4-turbo",
            "endpoint": "openai",
            "request_type": "chat_completion",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_tokens": 150,
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(seconds=1)).isoformat(),
            "latency_ms": 1000,
            "cost_usd": 0.005,
            "status": "success",
            "version": 1
        },
        {
            "span_id": str(uuid.uuid4()),
            "trace_id": trace_id,
            "parent_span_id": None,
            "project_id": project_id,
            "model": "gpt-4-turbo",
            "endpoint": "openai",
            "request_type": "chat_completion",
            "prompt_tokens": 200,
            "completion_tokens": 100,
            "total_tokens": 300,
            "start_time": (now + timedelta(milliseconds=100)).isoformat(),
            "end_time": (now + timedelta(seconds=2)).isoformat(),
            "latency_ms": 1900,
            "cost_usd": 0.010,
            "status": "success",
            "version": 1
        }
    ]
    
    insert_spans(spans)
    
    # Materialized views are updated synchronously in ClickHouse on insert
    time.sleep(0.5)
    
    # 1. Cost by Model
    res_cost = client.get(f"/api/v1/projects/{project_id}/cost-by-model?days=1")
    assert res_cost.status_code == 200
    data_cost = res_cost.json()
    assert data_cost["project_id"] == project_id
    cost_list = data_cost["cost_by_model"]
    assert len(cost_list) >= 1
    
    gpt4_data = next(item for item in cost_list if item["model"] == "gpt-4-turbo")
    assert gpt4_data["total_cost_usd"] == pytest.approx(0.015)
    assert gpt4_data["total_requests"] == 2
    
    # 2. Latency Percentiles
    res_latency = client.get(f"/api/v1/projects/{project_id}/latency-percentiles?days=1")
    assert res_latency.status_code == 200
    data_latency = res_latency.json()
    assert data_latency["project_id"] == project_id
    latency_list = data_latency["latency_percentiles"]
    assert len(latency_list) >= 1
    
    gpt4_lat = next(item for item in latency_list if item["model"] == "gpt-4-turbo")
    # Exact values depend on quantiles function approximation, but should be bounded
    assert 900 <= gpt4_lat["p50_ms"] <= 2000
    assert 900 <= gpt4_lat["p95_ms"] <= 2000
    assert 900 <= gpt4_lat["p99_ms"] <= 2000
    
    # 3. Traces
    res_trace = client.get(f"/api/v1/traces/{trace_id}")
    assert res_trace.status_code == 200
    data_trace = res_trace.json()
    assert data_trace["trace_id"] == trace_id
    assert len(data_trace["spans"]) == 2
    # Ensure ordered by start_time ASC
    assert data_trace["spans"][0]["latency_ms"] == 1000
    assert data_trace["spans"][1]["latency_ms"] == 1900
