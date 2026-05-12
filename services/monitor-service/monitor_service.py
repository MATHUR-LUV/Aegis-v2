"""
AEGIS Monitor Service
─────────────────────
Pings the Telemetry Service health endpoint every CHECK_INTERVAL_SECONDS.
If latency exceeds LATENCY_THRESHOLD_MS or the service returns an error,
it fires an incident into the incidents.new Kafka topic automatically.
"""

import asyncio
import json
import os
import time
import uuid
from datetime import datetime, timezone

import httpx
from aiokafka import AIOKafkaProducer

BOOTSTRAP          = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
TELEMETRY_URL      = os.getenv("TELEMETRY_SERVICE_URL", "http://telemetry-service:8081")
CHECK_INTERVAL     = int(os.getenv("CHECK_INTERVAL_SECONDS", "10"))
LATENCY_THRESHOLD  = int(os.getenv("LATENCY_THRESHOLD_MS", "500"))

# Track fired incidents to avoid duplicate storms
_last_incident_time: float = 0.0
COOLDOWN_SECONDS = 120   # only fire a new incident if the previous one is > 2 min old


async def check_health(client: httpx.AsyncClient) -> dict:
    """Ping /actuator/health and return latency + status."""
    start = time.monotonic()
    try:
        resp = await client.get(f"{TELEMETRY_URL}/actuator/health", timeout=5.0)
        latency_ms = (time.monotonic() - start) * 1000
        healthy = resp.status_code == 200
        return {
            "healthy": healthy,
            "latency_ms": round(latency_ms, 2),
            "status_code": resp.status_code,
            "error": None,
        }
    except Exception as exc:
        latency_ms = (time.monotonic() - start) * 1000
        return {
            "healthy": False,
            "latency_ms": round(latency_ms, 2),
            "status_code": None,
            "error": str(exc),
        }


async def get_service_metrics(client: httpx.AsyncClient) -> dict:
    """Fetch richer metrics from the telemetry service for incident context."""
    try:
        resp = await client.get(f"{TELEMETRY_URL}/metrics", timeout=5.0)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return {}


async def fire_incident(producer: AIOKafkaProducer, health: dict, metrics: dict):
    global _last_incident_time

    now = time.monotonic()
    if now - _last_incident_time < COOLDOWN_SECONDS:
        print(f"[Monitor] ⏳ Cooldown active — skipping duplicate incident fire.")
        return

    _last_incident_time = now

    error_detail = health.get("error") or f"HTTP {health.get('status_code','?')}"
    latency = health.get("latency_ms", 0)

    if not health["healthy"] and health["error"]:
        description = (
            f"Telemetry service is UNREACHABLE. Error: {error_detail}. "
            f"This may indicate a crash, network partition, or OOM kill."
        )
    else:
        description = (
            f"High latency detected on telemetry-service: {latency:.0f}ms "
            f"(threshold: {LATENCY_THRESHOLD}ms). "
            f"Possible causes: memory leak, slow DB query, resource exhaustion."
        )

    incident = {
        "incident_id": f"auto-{uuid.uuid4().hex[:8]}",
        "description": description,
        "service": "telemetry-service",
        "severity": "HIGH" if not health["healthy"] else "MEDIUM",
        "metrics": {
            "latency_ms": latency,
            "status_code": health.get("status_code"),
            **metrics,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    await producer.send_and_wait(
        "incidents.new",
        json.dumps(incident).encode()
    )
    print(f"[Monitor] 🚨 Incident fired! ID={incident['incident_id']} | {description[:80]}...")


async def main():
    print("[Monitor] 🟢 AEGIS Monitor Service starting...")
    print(f"[Monitor] Watching: {TELEMETRY_URL}")
    print(f"[Monitor] Interval: {CHECK_INTERVAL}s | Threshold: {LATENCY_THRESHOLD}ms")

    # Wait for kafka + telemetry to be available
    await asyncio.sleep(15)

    producer = AIOKafkaProducer(bootstrap_servers=BOOTSTRAP)
    await producer.start()
    print("[Monitor] Kafka producer ready.")

    async with httpx.AsyncClient() as client:
        while True:
            health = await check_health(client)
            ts = datetime.now(timezone.utc).strftime("%H:%M:%S")

            if health["healthy"] and health["latency_ms"] < LATENCY_THRESHOLD:
                print(f"[Monitor] ✅ {ts} | Healthy | {health['latency_ms']:.0f}ms")
            else:
                reason = health.get("error") or f"{health['latency_ms']:.0f}ms > {LATENCY_THRESHOLD}ms threshold"
                print(f"[Monitor] ❌ {ts} | UNHEALTHY | {reason}")
                metrics = await get_service_metrics(client)
                await fire_incident(producer, health, metrics)

            await asyncio.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    asyncio.run(main())
