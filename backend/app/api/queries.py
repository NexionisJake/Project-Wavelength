from fastapi import APIRouter, HTTPException, Query
from typing import List, Dict, Any, Optional
from datetime import datetime
import math
from app.db.clickhouse import get_client

router = APIRouter(prefix="/api/v1")

@router.get("/projects/{project_id}/cost-by-model")
def get_cost_by_model(project_id: str, days: int = Query(7, ge=1, le=90)):
    """Query the hourly_cost_by_model materialized view."""
    client = get_client()
    query = """
    SELECT
        model,
        sum(total_cost_usd) as total_cost,
        sum(request_count) as total_requests
    FROM observability.hourly_cost_by_model
    WHERE project_id = %(project_id)s
      AND hour >= now() - INTERVAL %(days)s DAY
    GROUP BY model
    ORDER BY total_cost DESC
    """
    try:
        rows = client.execute(query, {'project_id': project_id, 'days': days})
        return {
            "project_id": project_id,
            "days": days,
            "cost_by_model": [
                {
                    "model": row[0],
                    "total_cost_usd": row[1],
                    "total_requests": row[2]
                }
                for row in rows
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/projects/{project_id}/latency-percentiles")
def get_latency_percentiles(project_id: str, days: int = Query(7, ge=1, le=90)):
    """Query the daily latency materialized view."""
    client = get_client()
    # We use quantilesMerge to merge the states grouped by model
    query = """
    SELECT
        model,
        quantilesMerge(0.5, 0.95, 0.99)(latencies) as percentiles
    FROM observability.daily_latency_aggregates
    WHERE project_id = %(project_id)s
      AND day >= toDate(now() - INTERVAL %(days)s DAY)
    GROUP BY model
    """
    try:
        rows = client.execute(query, {'project_id': project_id, 'days': days})
        return {
            "project_id": project_id,
            "days": days,
            "latency_percentiles": [
                {
                    "model": row[0],
                    "p50_ms": row[1][0],
                    "p95_ms": row[1][1],
                    "p99_ms": row[1][2]
                }
                for row in rows
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/traces/{trace_id}")
def get_trace_spans(trace_id: str):
    """Query the raw spans table to fetch all spans for a specific trace, returning them ordered by start_time ASC."""
    client = get_client()
    query = """
    SELECT
        span_id,
        trace_id,
        parent_span_id,
        project_id,
        model,
        endpoint,
        request_type,
        prompt_text_ref,
        response_text_ref,
        prompt_tokens,
        completion_tokens,
        total_tokens,
        start_time,
        end_time,
        latency_ms,
        cost_usd,
        status,
        error_message,
        version
    FROM observability.spans
    WHERE trace_id = %(trace_id)s
    ORDER BY start_time ASC
    """
    try:
        rows = client.execute(query, {'trace_id': trace_id})
        return {
            "trace_id": trace_id,
            "spans": [
                {
                    "span_id": row[0],
                    "trace_id": row[1],
                    "parent_span_id": row[2],
                    "project_id": row[3],
                    "model": row[4],
                    "endpoint": row[5],
                    "request_type": row[6],
                    "prompt_text_ref": row[7],
                    "response_text_ref": row[8],
                    "prompt_tokens": row[9],
                    "completion_tokens": row[10],
                    "total_tokens": row[11],
                    "start_time": row[12].isoformat() if row[12] else None,
                    "end_time": row[13].isoformat() if row[13] else None,
                    "latency_ms": row[14],
                    "cost_usd": row[15],
                    "status": row[16],
                    "error_message": row[17],
                    "version": row[18]
                }
                for row in rows
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/projects/{project_id}/traces")
def get_project_traces(project_id: str, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    """Fetch trace summaries for a project, showing root spans or aggregated trace data."""
    client = get_client()
    query = """
    SELECT
        trace_id,
        min(start_time) as start_time,
        max(end_time) as end_time,
        sum(latency_ms) as total_latency_ms,
        sum(cost_usd) as total_cost_usd,
        sum(total_tokens) as total_tokens,
        groupArray(model) as models,
        groupArray(status) as statuses
    FROM observability.spans
    WHERE project_id = %(project_id)s
    GROUP BY trace_id
    ORDER BY start_time DESC
    LIMIT %(limit)s OFFSET %(offset)s
    """
    try:
        rows = client.execute(query, {'project_id': project_id, 'limit': limit, 'offset': offset})
        traces = []
        for row in rows:
            # Determine overall status: error if any span failed
            statuses = row[7]
            overall_status = "error" if "error" in statuses else "success"
            
            # Get unique models used in this trace
            models = list(set(row[6]))
            
            traces.append({
                "trace_id": row[0],
                "start_time": row[1].isoformat() if row[1] else None,
                "end_time": row[2].isoformat() if row[2] else None,
                "latency_ms": row[3],
                "cost_usd": row[4],
                "total_tokens": row[5],
                "models": models,
                "status": overall_status
            })
        
        return {
            "project_id": project_id,
            "traces": traces,
            "limit": limit,
            "offset": offset
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

import os
import redis
def get_redis():
    host = os.getenv("REDIS_HOST", "127.0.0.1")
    port = int(os.getenv("REDIS_PORT", "6379"))
    return redis.Redis(host=host, port=port, decode_responses=True)

@router.get("/projects/{project_id}/live-metrics")
def get_live_metrics(project_id: str):
    """Fetch 5-minute rolling TTL counters from Redis."""
    try:
        r = get_redis()
        spend = r.get(f"live_spend:{project_id}") or "0.0"
        reqs = r.get(f"live_requests:{project_id}") or "0"
        return {
            "project_id": project_id,
            "live_spend_5m": float(spend),
            "live_requests_5m": int(reqs)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Redis connection failed: {str(e)}")

@router.get("/projects/{project_id}/system-metrics")
def get_system_metrics(project_id: str):
    """Fetch total throughput, avg latency, and error rate for the last 24 hours."""
    client = get_client()
    query = """
    SELECT
        count() as total_requests,
        avg(latency_ms) as average_latency_ms,
        sum(if(status = 'error', 1, 0)) / nullIf(count(), 0) as error_rate
    FROM observability.spans
    WHERE project_id = %(project_id)s
      AND start_time >= now() - INTERVAL 1 DAY
    """
    try:
        rows = client.execute(query, {'project_id': project_id})
        row = rows[0] if rows else (0, 0.0, 0.0)
        total_requests = row[0]
        
        average_latency_ms = row[1]
        if average_latency_ms is None or math.isnan(average_latency_ms):
            average_latency_ms = 0.0
            
        error_rate = row[2]
        if error_rate is None or math.isnan(error_rate):
            error_rate = 0.0
        else:
            error_rate = error_rate * 100
        
        return {
            "project_id": project_id,
            "total_requests": total_requests,
            "average_latency_ms": average_latency_ms,
            "error_rate_percent": error_rate
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
