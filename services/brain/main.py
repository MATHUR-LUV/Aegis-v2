import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import agent_logic
import db_manager
import kafka_consumer as kc
import rag_manager as rag_mod
from models import ApprovalDecision, Incident


# ── Lifespan ───────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("[AEGIS Brain] Starting up...")
    await db_manager.init_db()

    await rag_mod.rag_manager.init_collections()
    if await rag_mod.rag_manager.collection_is_empty():
        print("[AEGIS Brain] Seeding knowledge base from /app/knowledge_base ...")
        await rag_mod.rag_manager.ingest_directory("/app/knowledge_base")

    producer = kc.KafkaProducerWrapper()
    await producer.start()
    agent_logic.kafka_producer = producer

    tasks = [
        asyncio.create_task(kc.consume_incidents()),
        asyncio.create_task(kc.consume_results()),
    ]
    print("[AEGIS Brain] Ready ✅")
    yield

    # Shutdown
    for t in tasks:
        t.cancel()
    await producer.stop()
    print("[AEGIS Brain] Shutdown complete.")


# ── App ────────────────────────────────────────────────────────────────────

app = FastAPI(title="AEGIS Brain API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health ─────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "service": "aegis-brain"}


# ── Incidents ──────────────────────────────────────────────────────────────

@app.get("/incidents")
async def list_incidents():
    return await db_manager.get_all_incidents()


@app.get("/incidents/{incident_id}/history")
async def get_incident_history(incident_id: str):
    return await db_manager.get_history(incident_id)


@app.get("/memory/similar")
async def get_similar_incidents(service: str, description: str = ""):
    """Dashboard calls this to show what AEGIS remembered before starting."""
    return await db_manager.get_incident_memory(service, description)


@app.get("/incidents/{incident_id}/steps")
async def get_successful_steps(incident_id: str):
    """Return only the successful steps for a given resolved incident."""
    return await db_manager.get_successful_steps(incident_id)


@app.get("/incidents/{incident_id}/explanation")
async def get_incident_explanation(incident_id: str):
    """
    Generate an AI explanation of the incident outcome.
    Called by the dashboard to show a human-readable summary.
    """
    import httpx, os
    OLLAMA_HOST  = os.getenv("OLLAMA_HOST",  "http://ollama:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")

    # Get incident and history
    incidents = await db_manager.get_all_incidents()
    incident = next((i for i in incidents if i["id"] == incident_id), None)
    if not incident:
        return {"explanation": "Incident not found.", "manual_steps": []}

    history = await db_manager.get_history(incident_id)
    status  = incident["status"]

    # Build a summary of what was done
    steps_summary = []
    for h in history:
        tool = h.get("tool_name", "?")
        if tool.startswith("__"):
            continue
        args    = {k: v for k, v in (h.get("tool_args") or {}).items()
                   if k != "__destructive__"}
        outcome = "succeeded" if h.get("status") == "EXECUTED" else "failed"
        result  = h.get("result") or {}
        # Extract a key insight from result
        insight = ""
        if isinstance(result.get("result"), dict):
            r = result["result"]
            if "status" in r:
                insight = f"(status: {r['status']})"
            elif "active_connections" in r:
                insight = f"(connections: {r['active_connections']}/{r['max_connections']})"
            elif "top_errors" in r:
                top = r["top_errors"][0] if r["top_errors"] else {}
                insight = f"(top error: {top.get('pattern','')})"
        steps_summary.append(f"  - {tool}({args}) → {outcome} {insight}")

    prompt = f"""You are an expert SRE summarizing an incident for a human engineer.

INCIDENT: {incident_id}
Service: {incident.get("service")}
Description: {incident.get("description")}
Final Status: {status}
{'Resolution Summary: ' + incident.get("summary","") if status == "RESOLVED" else ""}

STEPS TAKEN BY AI:
{chr(10).join(steps_summary) if steps_summary else "No steps taken."}

Write a clear, human-friendly explanation with these sections:
1. WHAT HAPPENED: 2-3 sentences explaining the root cause based on what was found.
2. WHAT WAS TRIED: Brief list of actions taken.
3. {"WHY IT WORKED: Explain what fixed it." if status == "RESOLVED" else "WHY IT FAILED: Explain why automated resolution was not possible."}
4. {"" if status == "RESOLVED" else "MANUAL STEPS NEEDED: Give 3-5 specific, concrete steps an engineer should take now."}

Be specific and technical but clear. No markdown headers, use plain text."""

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{OLLAMA_HOST}/api/chat",
                json={
                    "model": OLLAMA_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "options": {"temperature": 0.2, "num_predict": 600},
                }
            )
            resp.raise_for_status()
            explanation = resp.json()["message"]["content"]
    except Exception as e:
        explanation = (
            f"Could not generate AI explanation (LLM error: {e}). "
            f"Status: {status}. "
            f"Steps taken: {len(steps_summary)}. "
            f"{'Resolution: ' + incident.get('summary','') if status == 'RESOLVED' else 'Manual intervention required.'}"
        )

    return {
        "status":      status,
        "explanation": explanation,
        "steps_count": len(steps_summary),
        "service":     incident.get("service"),
    }


@app.post("/incidents/inject")
async def inject_incident(incident: Incident):
    """Manually inject an incident (for testing via dashboard or curl)."""
    asyncio.create_task(agent_logic.run_agent_loop(incident.model_dump()))
    return {"status": "accepted", "incident_id": incident.incident_id}


# ── Approvals ─────────────────────────────────────────────────────────────

@app.get("/approvals/pending")
async def list_pending_approvals():
    return await db_manager.get_pending_approvals()


@app.post("/approvals/{approval_id}/decide")
async def decide_approval(approval_id: int, decision: ApprovalDecision):
    """Dashboard calls this to approve or reject a dangerous action."""
    valid = {"approved", "rejected"}
    if decision.decision not in valid:
        raise HTTPException(400, f"decision must be one of {valid}")

    notified = agent_logic.notify_approval(approval_id, decision.decision)
    if not notified:
        # May have timed out already — just update DB
        await db_manager.update_approval_status(approval_id, decision.decision)

    return {"status": "ok", "approval_id": approval_id, "decision": decision.decision}


# ── Metrics ────────────────────────────────────────────────────────────────

@app.get("/metrics/{service}")
async def get_metrics(service: str, limit: int = 30):
    return await db_manager.get_recent_metrics(service, limit)
