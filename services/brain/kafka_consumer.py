import asyncio
import json
import os

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

import agent_logic

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")


class KafkaProducerWrapper:
    def __init__(self):
        self._producer = None

    async def start(self):
        self._producer = AIOKafkaProducer(
            bootstrap_servers=BOOTSTRAP,
            value_serializer=lambda v: json.dumps(v).encode(),
        )
        await self._producer.start()
        print("[Kafka] Producer started.")

    async def stop(self):
        if self._producer:
            await self._producer.stop()

    async def send_action(self, msg: dict):
        await self._producer.send_and_wait("actions.pending", msg)
        print(f"[Kafka] → Sent: {msg['tool_name']} / {msg['incident_id']}")


async def consume_incidents():
    consumer = AIOKafkaConsumer(
        "incidents.new",
        bootstrap_servers=BOOTSTRAP,
        group_id="brain-incident-consumer",
        value_deserializer=lambda b: json.loads(b.decode()),
        auto_offset_reset="earliest",
    )
    await consumer.start()
    print("[Kafka] Incident consumer ready on 'incidents.new'")
    try:
        async for msg in consumer:
            try:
                incident_data = msg.value
                print(f"[Kafka] ← Incident: {incident_data.get('incident_id','?')}")
                asyncio.create_task(agent_logic.run_agent_loop(incident_data))
            except Exception as e:
                print(f"[Kafka] Error processing incident message: {e}")
    finally:
        await consumer.stop()


async def consume_results():
    consumer = AIOKafkaConsumer(
        "actions.results",
        bootstrap_servers=BOOTSTRAP,
        group_id="brain-result-consumer",
        # Use latest so we don't replay stale results from old runs
        auto_offset_reset="latest",
    )
    await consumer.start()
    print("[Kafka] Result consumer ready on 'actions.results'")
    try:
        async for msg in consumer:
            try:
                raw = msg.value
                # Handle both bytes and already-deserialized dict
                if isinstance(raw, bytes):
                    result = json.loads(raw.decode())
                elif isinstance(raw, str):
                    result = json.loads(raw)
                else:
                    result = raw
                incident_id = result.get("incident_id")
                if incident_id:
                    delivered = agent_logic.notify_result(incident_id, result)
                    print(f"[Kafka] ← Result for {incident_id}: delivered={delivered}")
                else:
                    print(f"[Kafka] Result has no incident_id: {str(result)[:100]}")
            except Exception as e:
                print(f"[Kafka] Error processing result message: {e}")
    finally:
        await consumer.stop()
