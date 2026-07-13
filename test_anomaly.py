import httpx
import time
from datetime import datetime, timezone

url = "http://localhost:8000/v1/spans"

def send_span(trace_id, span_id, latency, tokens):
    import uuid
    from datetime import timedelta
    start_dt = datetime.now(timezone.utc)
    end_dt = start_dt + timedelta(milliseconds=latency)
    
    start_str = start_dt.isoformat().replace("+00:00", "Z")
    end_str = end_dt.isoformat().replace("+00:00", "Z")
    
    payload = [{
        "trace_id": str(uuid.uuid4()) if trace_id.endswith("-base") or trace_id.endswith("-spike") else trace_id,
        "span_id": str(uuid.uuid4()),
        "parent_span_id": None,
        "project_id": "integration_test_proj",
        "session_id": "anomaly_test",
        "start_time": start_str,
        "end_time": end_str,
        "latency_ms": latency,
        "model": "gpt-4-turbo",
        "endpoint": "openai",
        "request_type": "chat_completion",
        "prompt_tokens": tokens,
        "completion_tokens": tokens,
        "total_tokens": tokens + tokens,
        "status": "success"
    }]
    httpx.post(url, json=payload)

print("1. Establishing baseline...")
send_span("trace-base", "span-base", latency=200, tokens=50)

print("Waiting 2 seconds for the enrichment worker to process the baseline...")
time.sleep(2) 

print("2. Injecting massive latency and token spike!")
send_span("trace-spike", "span-spike", latency=6000, tokens=9500)
print("Done. Check the Cost Dashboard for the live alert toast.")
