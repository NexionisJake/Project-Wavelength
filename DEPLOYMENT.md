# Production Deployment & Scaling Runbook

This runbook outlines the required migration steps to take the LLM Observability Platform from the local `docker-compose` environment to a highly available, enterprise-grade production environment.

## 1. Migrating to Multi-Broker Kafka

For production scale and fault tolerance, a single-node Redpanda cluster is insufficient.

**Migration Steps:**
1. Provision a multi-broker Kafka cluster (e.g., MSK, Confluent Cloud, or 3+ self-hosted nodes).
2. Set `KAFKA_BOOTSTRAP_SERVERS` in `.env` to the comma-separated list of brokers.
3. **Partition Strategy:** Update the topic creation script to provision `llm.spans.raw` with a minimum of 12 partitions (or scaled based on your maximum concurrent worker count).
4. **Replication:** Ensure the replication factor is set to 3 for data durability.

## 2. Swapping MinIO for AWS S3

MinIO provides an S3-compatible API for local development, but AWS S3 (or GCP Cloud Storage) should be used in production for unlimited scalability of raw prompt/response payload storage.

**Migration Steps:**
1. Create a private AWS S3 bucket (e.g., `prod-observability-payloads`).
2. Update the `.env` variables:
   ```env
   MINIO_BUCKET=prod-observability-payloads
   # Point to actual AWS S3 instead of local MinIO
   MINIO_ENDPOINT=https://s3.us-east-1.amazonaws.com
   MINIO_ACCESS_KEY=<AWS_ACCESS_KEY>
   MINIO_SECRET_KEY=<AWS_SECRET_KEY>
   ```
3. **Lifecycle Policies:** Apply an S3 Lifecycle rule to expire objects in the `responses/` and `prompts/` prefixes after 30 days to optimize storage costs, as raw payloads are rarely analyzed after initial anomaly detection.

## 3. Kubernetes Readiness and Liveness Probes

To ensure the FastAPI collector remains highly available and doesn't route traffic to frozen instances, configure strict health checks in your Kubernetes `Deployment` manifests.

**Kubernetes Configuration (`deployment.yaml`):**
```yaml
livenessProbe:
  httpGet:
    path: /api/health
    port: 8000
  initialDelaySeconds: 15
  periodSeconds: 20
  timeoutSeconds: 5
  failureThreshold: 3

readinessProbe:
  httpGet:
    path: /api/health
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10
  timeoutSeconds: 3
  successThreshold: 1
```

*Note: Ensure the `/api/health` endpoint on FastAPI checks the Redis connection state and Kafka producer buffer availability before returning HTTP 200.*

## 4. ClickHouse Cluster Topology

A single ClickHouse node will eventually become a bottleneck for heavy analytical dashboard queries.
- Deploy a ClickHouse cluster using ClickHouse Keeper (or ZooKeeper) for replication.
- Use `ReplicatedMergeTree` engine for the `spans` and `metrics` tables instead of the standard `MergeTree`.
- Route frontend dashboard queries through a ClickHouse proxy (e.g., chproxy) to handle query load balancing and caching.
