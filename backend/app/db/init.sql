CREATE DATABASE IF NOT EXISTS observability;

CREATE TABLE IF NOT EXISTS observability.spans (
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
ORDER BY (project_id, toStartOfHour(start_time), trace_id)
TTL start_time + INTERVAL 14 DAY;

-- Pre-Aggregation (Materialized Views)

-- 1. Hourly Cost by Model
CREATE TABLE IF NOT EXISTS observability.hourly_cost_by_model (
    project_id String,
    model String,
    hour DateTime,
    total_cost_usd Float64,
    request_count UInt64
) ENGINE = SummingMergeTree((total_cost_usd, request_count))
ORDER BY (project_id, model, hour);

CREATE MATERIALIZED VIEW IF NOT EXISTS observability.hourly_cost_by_model_mv
TO observability.hourly_cost_by_model AS
SELECT
    project_id,
    model,
    toStartOfHour(start_time) AS hour,
    sum(cost_usd) AS total_cost_usd,
    count() AS request_count
FROM observability.spans
GROUP BY project_id, model, hour;

-- 2. Daily Latency Aggregates (using AggregatingMergeTree and quantiles)
-- We'll use quantilesState to pre-aggregate quantiles, and quantilesMerge to read them.
CREATE TABLE IF NOT EXISTS observability.daily_latency_aggregates (
    project_id String,
    model String,
    day Date,
    latencies AggregateFunction(quantiles(0.5, 0.95, 0.99), UInt32)
) ENGINE = AggregatingMergeTree()
ORDER BY (project_id, model, day);

CREATE MATERIALIZED VIEW IF NOT EXISTS observability.daily_latency_aggregates_mv
TO observability.daily_latency_aggregates AS
SELECT
    project_id,
    model,
    toDate(start_time) AS day,
    quantilesState(0.5, 0.95, 0.99)(latency_ms) AS latencies
FROM observability.spans
GROUP BY project_id, model, day;
