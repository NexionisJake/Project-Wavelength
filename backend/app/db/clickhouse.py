import os
import json
from datetime import datetime
from typing import List, Dict, Any
from clickhouse_driver import Client

def get_client() -> Client:
    """Get clickhouse client based on host and port configuration."""
    host = os.getenv("CLICKHOUSE_HOST", "127.0.0.1")
    # If host is localhost/127.0.0.1 (local host machine), map to port 9003.
    # If host is ClickHouse container (inside docker network), use port 9000.
    port = int(os.getenv("CLICKHOUSE_PORT", "9003" if host in ("127.0.0.1", "localhost") else "9000"))
    db = os.getenv("CLICKHOUSE_DB", "observability")
    
    return Client(host=host, port=port, database=db, settings={'use_client_time_zone': True})

def init_db() -> None:
    """Initialize the observability database and spans table."""
    host = os.getenv("CLICKHOUSE_HOST", "127.0.0.1")
    port = int(os.getenv("CLICKHOUSE_PORT", "9003" if host in ("127.0.0.1", "localhost") else "9000"))
    
    # Connect to system/default database first to ensure Target DB exists
    sys_client = Client(host=host, port=port)
    sys_client.execute("CREATE DATABASE IF NOT EXISTS observability")
    
    client = get_client()
    
    create_table_query = """
    CREATE TABLE IF NOT EXISTS spans (
        span_id String,
        trace_id String,
        parent_span_id Nullable(String),
        project_id String,
        model String,
        endpoint String,
        request_type String,
        prompt_text_ref Nullable(String),
        response_text_ref Nullable(String),
        system_prompt_ref Nullable(String),
        prompt_tokens UInt32,
        completion_tokens UInt32,
        total_tokens UInt32,
        start_time DateTime64(6, 'UTC'),
        end_time DateTime64(6, 'UTC'),
        latency_ms UInt32,
        time_to_first_token_ms Nullable(UInt32),
        cost_usd Float64,
        status String,
        error_message Nullable(String),
        error_code Nullable(String),
        attributes String,
        version UInt32
    ) ENGINE = ReplacingMergeTree(version)
    PARTITION BY toYYYYMM(start_time)
    ORDER BY (project_id, start_time, trace_id, span_id)
    """
    client.execute(create_table_query)

def insert_spans(spans: List[Dict[str, Any]]) -> None:
    """Bulk insert spans into ClickHouse."""
    client = get_client()
    
    query = """
    INSERT INTO spans (
        span_id, trace_id, parent_span_id, project_id, model, endpoint, request_type,
        prompt_text_ref, response_text_ref, system_prompt_ref, prompt_tokens,
        completion_tokens, total_tokens, start_time, end_time, latency_ms,
        time_to_first_token_ms, cost_usd, status, error_message, error_code,
        attributes, version
    ) VALUES
    """
    
    data = []
    for s in spans:
        attributes_str = json.dumps(s.get("attributes", {}))
        
        # Parse start and end times to native datetimes if they are ISO strings
        def parse_dt(dt_val):
            if isinstance(dt_val, str):
                dt_str = dt_val.replace("Z", "+00:00")
                return datetime.fromisoformat(dt_str)
            return dt_val

        data.append((
            s.get("span_id"),
            s.get("trace_id"),
            s.get("parent_span_id"),
            s.get("project_id"),
            s.get("model"),
            s.get("endpoint"),
            s.get("request_type"),
            s.get("prompt_text_ref"),
            s.get("response_text_ref"),
            s.get("system_prompt_ref"),
            s.get("prompt_tokens", 0),
            s.get("completion_tokens", 0),
            s.get("total_tokens", 0),
            parse_dt(s.get("start_time")),
            parse_dt(s.get("end_time")),
            s.get("latency_ms", 0),
            s.get("time_to_first_token_ms"),
            s.get("cost_usd", 0.0),
            s.get("status"),
            s.get("error_message"),
            s.get("error_code"),
            attributes_str,
            s.get("version", 1)
        ))
        
    if data:
        client.execute(query, data)
