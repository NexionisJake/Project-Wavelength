import os
import json
import logging
import signal
import time
import redis
import boto3
from botocore.client import Config
from confluent_kafka import Consumer
from confluent_kafka.admin import AdminClient, NewTopic

# Import database inserter and schema validation helpers
from app.db.clickhouse import init_db as init_clickhouse, insert_spans

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("enrichment_worker")

# Global shutdown state
running = True

# Connections
redis_client = None
s3_client = None
pricing_dict = {}
bucket_name = os.getenv("MINIO_BUCKET", "observability-payloads")

def handle_sigterm(signum, frame):
    global running
    logger.info("Received shutdown signal. Stopping worker...")
    running = False

signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

def load_pricing():
    global pricing_dict
    dir_path = os.path.dirname(os.path.realpath(__file__))
    pricing_file = os.path.join(dir_path, "pricing-2026.json")
    try:
        with open(pricing_file, "r") as f:
            pricing_dict = json.load(f)
        logger.info(f"Loaded pricing configuration from {pricing_file}")
    except Exception as e:
        logger.error(f"Failed to load pricing config: {e}. Using hardcoded fallbacks.")
        pricing_dict = {
            "default": {
                "input_cost_per_token": 0.0000015,
                "output_cost_per_token": 0.000002
            }
        }

def init_services():
    global redis_client, s3_client, bucket_name
    
    # 1. ClickHouse setup
    try:
        init_clickhouse()
        logger.info("ClickHouse database and schema initialized successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize ClickHouse: {e}")
        # Continue in case ClickHouse is starting up and we want to retry later
        
    # 2. Redis Setup
    redis_host = os.getenv("REDIS_HOST", "127.0.0.1")
    redis_port = int(os.getenv("REDIS_PORT", "6379"))
    redis_client = redis.Redis(host=redis_host, port=redis_port, decode_responses=True)
    logger.info(f"Connected to Redis at {redis_host}:{redis_port}")
    
    # 3. MinIO / S3 Setup
    minio_host = os.getenv("MINIO_HOST", "127.0.0.1")
    minio_port = os.getenv("MINIO_PORT", "9000")
    minio_endpoint = os.getenv("MINIO_ENDPOINT", f"http://{minio_host}:{minio_port}")
    minio_access = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
    minio_secret = os.getenv("MINIO_SECRET_KEY", "minioadmin")
    
    s3_client = boto3.client(
        's3',
        endpoint_url=minio_endpoint,
        aws_access_key_id=minio_access,
        aws_secret_access_key=minio_secret,
        config=Config(signature_version='s3v4'),
        region_name='us-east-1'
    )
    
    # Create bucket if not exists
    try:
        s3_client.create_bucket(Bucket=bucket_name)
        logger.info(f"MinIO bucket '{bucket_name}' ready.")
    except Exception:
        # Bucket might already exist
        pass

def create_kafka_topic_if_not_exists():
    kafka_bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092")
    admin = AdminClient({'bootstrap.servers': kafka_bootstrap_servers})
    
    topic = os.getenv("KAFKA_TOPIC", "llm.spans.raw")
    try:
        meta = admin.list_topics(timeout=5.0)
        if topic in meta.topics:
            logger.info(f"Kafka topic '{topic}' already exists.")
            return
            
        new_topic = NewTopic(topic, num_partitions=3, replication_factor=1)
        futures = admin.create_topics([new_topic])
        futures[topic].result()
        logger.info(f"Kafka topic '{topic}' created successfully.")
    except Exception as e:
        logger.error(f"Failed to verify/create Kafka topic '{topic}': {e}")

def process_span(span_data: dict) -> None:
    span_id = span_data.get("span_id")
    if not span_id:
        logger.warning("Discarding incoming message: missing span_id.")
        return

    # 1. Idempotency Check (Redis-backed deduplication filter)
    redis_key = f"span:processed:{span_id}"
    is_new = redis_client.set(redis_key, "1", ex=86400, nx=True)
    if not is_new:
        logger.info(f"Duplicate span_id '{span_id}' detected. Skipping enrichment.")
        return

    # 2. Extract large prompt/response text and offload to MinIO object storage
    prompt_text = span_data.pop("prompt", None)
    response_text = span_data.pop("response", None)

    if prompt_text is not None:
        prompt_key = f"prompts/{span_id}.txt"
        s3_client.put_object(
            Bucket=bucket_name,
            Key=prompt_key,
            Body=str(prompt_text).encode('utf-8'),
            ContentType="text/plain"
        )
        span_data["prompt_text_ref"] = f"minio://{bucket_name}/{prompt_key}"

    if response_text is not None:
        response_key = f"responses/{span_id}.txt"
        s3_client.put_object(
            Bucket=bucket_name,
            Key=response_key,
            Body=str(response_text).encode('utf-8'),
            ContentType="text/plain"
        )
        span_data["response_text_ref"] = f"minio://{bucket_name}/{response_key}"

    # 3. Calculate Cost
    endpoint = span_data.get("endpoint", "openai")
    model = span_data.get("model", "unknown")
    prompt_tokens = span_data.get("prompt_tokens", 0)
    completion_tokens = span_data.get("completion_tokens", 0)

    endpoint_pricing = pricing_dict.get(endpoint, {})
    model_pricing = endpoint_pricing.get(model)
    if not model_pricing:
        model_pricing = pricing_dict.get("default", {})

    input_rate = model_pricing.get("input_cost_per_token", 0.0)
    output_rate = model_pricing.get("output_cost_per_token", 0.0)
    cost = (prompt_tokens * input_rate) + (completion_tokens * output_rate)
    
    span_data["cost_usd"] = cost
    span_data["total_tokens"] = prompt_tokens + completion_tokens

    # 4. Dual-Write Metrics & EWMA Anomaly Detection
    project_id = span_data.get("project_id", "default_project")
    latency_ms = span_data.get("latency_ms", 0)

    # Increment real-time rolling counters (5-min TTL)
    live_spend_key = f"live_spend:{project_id}"
    live_reqs_key = f"live_requests:{project_id}"
    
    redis_client.incrbyfloat(live_spend_key, cost)
    redis_client.expire(live_spend_key, 300)
    
    redis_client.incr(live_reqs_key)
    redis_client.expire(live_reqs_key, 300)

    # EWMA settings
    alpha_latency = 0.15
    alpha_cost = 0.20

    # Latency EWMA
    latency_key = f"ewma:latency:{project_id}:{model}"
    old_latency_ewma_str = redis_client.get(latency_key)
    if old_latency_ewma_str is None:
        redis_client.set(latency_key, str(latency_ms))
        old_latency_ewma = float(latency_ms)
    else:
        old_latency_ewma = float(old_latency_ewma_str)
        new_latency_ewma = (alpha_latency * latency_ms) + ((1.0 - alpha_latency) * old_latency_ewma)
        redis_client.set(latency_key, str(new_latency_ewma))

        if old_latency_ewma > 0 and latency_ms > 2.0 * old_latency_ewma:
            anomaly = {
                "span_id": span_id,
                "project_id": project_id,
                "model": model,
                "metric": "latency",
                "value": latency_ms,
                "baseline": old_latency_ewma
            }
            redis_client.publish("anomalies", json.dumps(anomaly))
            logger.warning(f"ANOMALY: Latency spike detected! Span {span_id} latency {latency_ms}ms is > 2x baseline of {old_latency_ewma:.2f}ms")

    # Cost EWMA
    cost_key = f"ewma:cost:{project_id}:{model}"
    old_cost_ewma_str = redis_client.get(cost_key)
    if old_cost_ewma_str is None:
        redis_client.set(cost_key, str(cost))
        old_cost_ewma = cost
    else:
        old_cost_ewma = float(old_cost_ewma_str)
        new_cost_ewma = (alpha_cost * cost) + ((1.0 - alpha_cost) * old_cost_ewma)
        redis_client.set(cost_key, str(new_cost_ewma))

        if old_cost_ewma > 0.000001 and cost > 2.0 * old_cost_ewma:
            anomaly = {
                "span_id": span_id,
                "project_id": project_id,
                "model": model,
                "metric": "cost",
                "value": cost,
                "baseline": old_cost_ewma
            }
            redis_client.publish("anomalies", json.dumps(anomaly))
            logger.warning(f"ANOMALY: Cost spike detected! Span {span_id} cost ${cost:.6f} is > 2x baseline of ${old_cost_ewma:.6f}")

    # 5. Insert structured data to ClickHouse
    insert_spans([span_data])

def main():
    global running
    logger.info("Initializing Enrichment Worker process...")
    
    load_pricing()
    init_services()
    create_kafka_topic_if_not_exists()

    kafka_bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092")
    topic = os.getenv("KAFKA_TOPIC", "llm.spans.raw")

    conf = {
        'bootstrap.servers': kafka_bootstrap_servers,
        'group.id': 'enrichment-worker-group',
        'auto.offset.reset': 'earliest',
        'enable.auto.commit': False,  # Manual commits to guarantee processing delivery safety
        'isolation.level': 'read_committed'
    }

    consumer = Consumer(conf)
    consumer.subscribe([topic])
    logger.info(f"Kafka consumer successfully subscribed to '{topic}' topic.")

    while running:
        msg = consumer.poll(timeout=1.0)
        if msg is None:
            continue
        if msg.error():
            logger.error(f"Consumer poll error: {msg.error()}")
            continue

        try:
            raw_val = msg.value().decode('utf-8')
            span_payload = json.loads(raw_val)
            
            process_span(span_payload)
            
            # Commit offsets synchronously after storage egress and storage is verified
            consumer.commit(message=msg, asynchronous=False)
        except Exception as e:
            logger.error(f"Failed to process consumed Kafka message: {e}", exc_info=True)
            # Sleep briefly on error to avoid tight loops on persistent system errors
            time.sleep(1.0)

    logger.info("Worker loop stopped. Closing consumer...")
    consumer.close()
    logger.info("Enrichment Worker shutdown complete.")

if __name__ == "__main__":
    main()
