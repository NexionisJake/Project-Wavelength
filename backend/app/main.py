import os
import json
import logging
from typing import List
from fastapi import FastAPI, HTTPException, status
from confluent_kafka import Producer

from app.schema import Span

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("collector")

from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="LLM Observability Collector")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.api.queries import router as queries_router
from app.api.alerts import router as alerts_router
app.include_router(queries_router)
app.include_router(alerts_router, prefix="/api/v1")
# Global Kafka Producer instance
producer = None

@app.on_event("startup")
def startup_event():
    global producer
    kafka_bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092")
    conf = {
        'bootstrap.servers': kafka_bootstrap_servers,
        'client.id': 'collector-producer',
        # Batching configuration for high throughput
        'queue.buffering.max.messages': 100000,
        'queue.buffering.max.ms': 10,
        'batch.num.messages': 1000,
    }
    try:
        producer = Producer(conf)
        logger.info(f"Kafka Producer successfully initialized to {kafka_bootstrap_servers}.")
    except Exception as e:
        logger.critical(f"Failed to initialize Kafka Producer: {e}")
        raise e

@app.on_event("shutdown")
def shutdown_event():
    global producer
    if producer:
        logger.info("Flushing Kafka Producer messages before shutdown...")
        producer.flush(3.0)

def delivery_report(err, msg):
    """Callback invoked on message delivery delivery success/failure."""
    if err is not None:
        logger.error(f"Message delivery failed: {err}")

@app.post("/v1/spans", status_code=status.HTTP_202_ACCEPTED)
@app.post("/api/spans", status_code=status.HTTP_202_ACCEPTED)
async def ingest_spans(spans: List[Span]):
    global producer
    if not producer:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion pipeline offline"
        )
    
    topic = os.getenv("KAFKA_TOPIC", "llm.spans.raw")
    
    for span in spans:
        try:
            # Serialize the validated span Pydantic model to JSON
            span_json = span.model_dump_json()
            
            # Partitioning strategy: route all spans of a trace to same partition using trace_id
            key = span.trace_id.encode('utf-8')
            
            producer.produce(
                topic,
                key=key,
                value=span_json.encode('utf-8'),
                callback=delivery_report
            )
        except Exception as e:
            logger.error(f"Failed to produce message: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to queue span payload: {str(e)}"
            )
            
    # Serve internal queue deliveries
    producer.poll(0)
    
    return {"status": "Accepted", "count": len(spans)}
