import asyncpg
import os
import json
from datetime import datetime, timezone
from typing import Optional

_pool: Optional[asyncpg.Pool] = None

DSN = (
    f"postgresql://{os.getenv('POSTGRES_USER','aegis')}:"
    f"{os.getenv('POSTGRES_PASSWORD','aegis_secret')}@"
    f"{os.getenv('POSTGRES_HOST','localhost')}:"
    f"{os.getenv('POSTGRES_PORT','5432')}/"
    f"{os.getenv('POSTGRES_DB','aegis_prod')}"
)


async def init_db():
    global _pool
    _pool = await asyncpg.create_pool(DSN, min_size=2, max_size=10)


async def get_pool() -> asyncpg.Pool:
    if _pool is None:
        await init_db()
    return _pool


# ── Incidents ──────────────────────────────────────────────────────────────

async def create_incident(incident_id: str, description: str, service: str, severity: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO incidents (id, description, service, severity, status)
               VALUES ($1, $2, $3, $4, 'IN_PROGRESS')
               ON CONFLICT (id) DO NOTHING""",
            incident_id, description, service, severity
        )


async def resolve_incident(incident_id: str, summary: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE incidents SET status='RESOLVED', resolved_at=NOW(), summary=$2
               WHERE id=$1""",
            incident_id, summary
        )


async def fail_incident(incident_id: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE incidents SET status='FAILED' WHERE id=$1",
            incident_id
        )


async def get_all_incidents() -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM incidents ORDER BY created_at DESC LIMIT 50"
        )
        return [dict(r) for r in rows]


# ── Remediation History ────────────────────────────────────────────────────

async def add_history_record(
    incident_id: str, attempt: int, tool_name: str,
    tool_args: dict, thought: str
) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO remediation_history
               (incident_id, attempt_number, tool_name, tool_args, thought)
               VALUES ($1, $2, $3, $4, $5)
               RETURNING id""",
            incident_id, attempt, tool_name,
            json.dumps(tool_args), thought
        )
        return row["id"]


async def update_record_result(record_id: int, result: dict, success: bool):
    pool = await get_pool()
    status = "EXECUTED" if success else "FAILED"
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE remediation_history
               SET result=$2, status=$3, executed_at=NOW()
               WHERE id=$1""",
            record_id, json.dumps(result), status
        )


async def get_history(incident_id: str) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT * FROM remediation_history
               WHERE incident_id=$1 ORDER BY attempt_number""",
            incident_id
        )
        result = []
        for r in rows:
            d = dict(r)
            if d.get("tool_args"):
                d["tool_args"] = json.loads(d["tool_args"])
            if d.get("result"):
                d["result"] = json.loads(d["result"])
            result.append(d)
        return result


# ── Approvals ─────────────────────────────────────────────────────────────

async def create_approval(
    history_id: int, incident_id: str,
    tool_name: str, tool_args: dict, thought: str,
    is_destructive: bool = False
) -> int:
    pool = await get_pool()
    enriched = {**tool_args, "__destructive__": is_destructive}
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO approvals (history_id, incident_id, tool_name, tool_args, thought)
               VALUES ($1, $2, $3, $4, $5)
               RETURNING id""",
            history_id, incident_id, tool_name, json.dumps(enriched), thought
        )
        return row["id"]


async def update_approval_status(approval_id: int, status: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE approvals SET status=$2, decided_at=NOW() WHERE id=$1",
            approval_id, status.upper()
        )


async def get_pending_approvals() -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM approvals WHERE status='PENDING' ORDER BY created_at DESC"
        )
        result = []
        for r in rows:
            d = dict(r)
            if d.get("tool_args"):
                d["tool_args"] = json.loads(d["tool_args"])
            result.append(d)
        return result


# ── Metrics ───────────────────────────────────────────────────────────────

async def record_metrics(service: str, cpu: float, ram: float, latency: float,
                         error_rate: float, healthy: bool):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO service_metrics
               (service_name, cpu_pct, ram_pct, latency_ms, error_rate, is_healthy)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            service, cpu, ram, latency, error_rate, healthy
        )


async def get_recent_metrics(service: str, limit: int = 30) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT * FROM service_metrics
               WHERE service_name=$1 ORDER BY recorded_at DESC LIMIT $2""",
            service, limit
        )
        return [dict(r) for r in rows]


# ══════════════════════════════════════════════════════════════════
# INCIDENT MEMORY — find past similar incidents and their solutions
# ══════════════════════════════════════════════════════════════════

async def find_similar_resolved_incidents(
    service: str,
    description: str,
    limit: int = 3
) -> list:
    """
    Find past RESOLVED incidents that are similar to the current one.
    Uses three strategies in order of precision:
      1. Same service + resolved (most relevant)
      2. Fuzzy description match via pg_trgm similarity
      3. Keyword overlap fallback
    Returns at most `limit` incidents, most recent first.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Strategy 1: Same service, resolved, most recent
        same_service = await conn.fetch(
            """
            SELECT id, description, service, summary, resolved_at,
                   similarity(description, $2) AS sim_score
            FROM incidents
            WHERE status = 'RESOLVED'
              AND service = $1
            ORDER BY resolved_at DESC
            LIMIT $3
            """,
            service, description, limit
        )

        # Strategy 2: Fuzzy text similarity across all services
        fuzzy = await conn.fetch(
            """
            SELECT id, description, service, summary, resolved_at,
                   similarity(description, $1) AS sim_score
            FROM incidents
            WHERE status = 'RESOLVED'
              AND id NOT IN (SELECT id FROM incidents WHERE service = $2)
            ORDER BY similarity(description, $1) DESC
            LIMIT $3
            """,
            description, service, limit
        )

        # Merge, deduplicate, sort by sim_score descending
        # Only include incidents with meaningful similarity (>= 25%)
        # Same-service incidents need >= 15% (more lenient - same context)
        # Cross-service incidents need >= 30% (stricter - must be genuinely similar)
        seen = set()
        merged = []
        for row in list(same_service):
            d = dict(row)
            if d["id"] not in seen and d.get("sim_score", 0) >= 0.15:
                seen.add(d["id"])
                merged.append(d)
        for row in list(fuzzy):
            d = dict(row)
            if d["id"] not in seen and d.get("sim_score", 0) >= 0.30:
                seen.add(d["id"])
                merged.append(d)

        merged.sort(key=lambda x: x.get("sim_score", 0), reverse=True)
        return merged[:limit]


async def get_successful_steps(incident_id: str) -> list:
    """
    Return the EXECUTED (successful) remediation steps for a given incident,
    in order. Used to replay a known-good solution.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT attempt_number, tool_name, tool_args, thought, result
            FROM remediation_history
            WHERE incident_id = $1
              AND status = 'EXECUTED'
            ORDER BY attempt_number
            """,
            incident_id
        )
        out = []
        for r in rows:
            d = dict(r)
            if d.get("tool_args"):
                d["tool_args"] = json.loads(d["tool_args"]) \
                    if isinstance(d["tool_args"], str) else d["tool_args"]
            if d.get("result"):
                d["result"] = json.loads(d["result"]) \
                    if isinstance(d["result"], str) else d["result"]
            out.append(d)
        return out


async def get_incident_memory(service: str, description: str) -> dict:
    """
    High-level function called by the agent at the start of each incident.
    Returns a structured memory object with past similar incidents and
    their proven solutions so the LLM can try them first.
    """
    similar = await find_similar_resolved_incidents(service, description)
    if not similar:
        return {"found": False, "incidents": []}

    enriched = []
    for inc in similar:
        steps = await get_successful_steps(inc["id"])
        # Filter out noise — only include tool calls that actually did something
        meaningful = [
            s for s in steps
            if s["tool_name"] not in ("examine_system_metrics",)
            or len(steps) <= 2  # if that's all we have, include it
        ]
        enriched.append({
            "incident_id":  inc["id"],
            "service":      inc["service"],
            "description":  inc["description"][:200],
            "summary":      inc.get("summary", ""),
            "resolved_at":  str(inc.get("resolved_at", "")),
            "sim_score":    round(float(inc.get("sim_score", 0)), 3),
            "steps":        meaningful,
        })

    return {"found": True, "incidents": enriched}


async def update_incident_keywords(incident_id: str, keywords: str):
    """Store extracted keywords for faster future matching."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE incidents SET keywords = $2 WHERE id = $1",
            incident_id, keywords
        )
