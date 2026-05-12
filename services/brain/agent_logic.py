"""
AEGIS Brain — Agent Logic v9
Improvements:
  1. Verification step after every remediation — checks if incident is resolved
  2. Repetition guard — blocks calling same tool+args twice in a row
  3. Manual escalation — when max attempts hit, creates an approval record
     so the dashboard shows a "needs human help" state instead of silent fail
"""

import asyncio
import json
import os
import re
import httpx

import db_manager
import rag_manager as rag_mod
from models import Incident, LLMAction

OLLAMA_HOST  = os.getenv("OLLAMA_HOST",  "http://ollama:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
GATEWAY_URL  = os.getenv("GATEWAY_URL",  "http://action-gateway:8082")
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "10"))

DESTRUCTIVE_TOOLS = {"restart_service", "scale_replicas", "rollback_deployment"}
SAFE_TOOLS = {
    "fetch_logs", "examine_system_metrics", "analyze_error_logs",
    "checkDatabaseHealth", "run_sql_query",
}

ALL_TOOLS_DOC = """
SAFE/DIAGNOSTIC TOOLS (execute automatically):
  fetch_logs(service: str, time_range: str)
  examine_system_metrics(service: str)
  analyze_error_logs(service: str)
  checkDatabaseHealth()
  run_sql_query(query: str)   [SELECT only]

REMEDIATION TOOLS (require human approval):
  restart_service(service_name: str)
  scale_replicas(service: str, count: int)
  rollback_deployment(deployment_id: str)

TERMINAL:
  resolve_incident(incident_id: str, summary: str)
    → Call this when you have confirmed the issue is fixed.
  escalate_to_human(reason: str)
    → Call this when you have exhausted all options and need human intervention.
"""

BASE_SYSTEM_PROMPT = f"""You are AEGIS, an autonomous AI Site Reliability Engineer.

CRITICAL RULES:
1. Start by investigating: fetch logs, check metrics, query DB to understand the problem.
2. After gathering 2-3 data points, propose a fix (restart/scale/rollback).
3. After ANY remediation action, you MUST call examine_system_metrics to verify.
   - If metrics show is_healthy=true AND latency < 200ms → call resolve_incident immediately.
   - If metrics still degraded → try a different remediation.
4. HOW TO KNOW IF RESOLVED:
   - examine_system_metrics returns is_healthy=true → RESOLVED
   - analyze_error_logs returns no top_errors → RESOLVED
   - restart/scale/rollback returned SUCCESS + metrics are now healthy → RESOLVED
5. DO NOT keep investigating after a remediation succeeds. Verify once then resolve.
6. NEVER call the same tool+args twice. If stuck, try a different approach.
7. If 2+ remediations have been tried and metrics are still degraded → escalate_to_human.
8. Only SELECT queries for run_sql_query.
9. Call exactly ONE tool per turn.

{ALL_TOOLS_DOC}

DECISION GUIDE:
- Logs show connection/pool errors → restart_service
- Logs show OOM/memory leak → restart_service  
- Error rate spiked after deployment → rollback_deployment
- High load / traffic spike → scale_replicas
- After successful restart + healthy metrics → resolve_incident NOW

RESPONSE FORMAT — valid JSON only, no markdown:
{{
  "thought": "<what I found, what I tried, what the result shows, my conclusion>",
  "action": "<tool_name>",
  "args": {{"param": "value"}},
  "is_resolved": false
}}
"""

_pending_approvals: dict[int, asyncio.Future] = {}
kafka_producer = None


# ── LLM ─────────────────────────────────────────────────────────────────────

async def _call_ollama(messages: list) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 900},
    }
    async with httpx.AsyncClient(timeout=300.0) as client:
        resp = await client.post(f"{OLLAMA_HOST}/api/chat", json=payload)
        resp.raise_for_status()
        return resp.json()["message"]["content"]


def _parse_llm(raw: str) -> LLMAction:
    try:
        return LLMAction(**json.loads(raw))
    except Exception:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                return LLMAction(**json.loads(m.group()))
            except Exception:
                pass
    return LLMAction(
        thought="Could not parse LLM response. Checking metrics.",
        action="examine_system_metrics",
        args={"service": "unknown"},
    )


def _format_memory(memory: dict) -> str:
    if not memory.get("found"):
        return (
            "PAST INCIDENT MEMORY: No similar resolved incidents found. "
            "Investigate from scratch."
        )
    lines = ["PAST INCIDENT MEMORY — try these proven solutions FIRST:\n"]
    for i, inc in enumerate(memory["incidents"], 1):
        lines.append(f"Past Incident #{i} ({inc['sim_score']:.0%} similar)")
        lines.append(f"  Service: {inc['service']}")
        lines.append(f"  Summary: {inc['summary']}")
        if inc["steps"]:
            lines.append("  Proven steps that WORKED:")
            for s in inc["steps"]:
                a = {k: v for k, v in (s.get("tool_args") or {}).items()
                     if k != "__destructive__"}
                lines.append(f"    → {s['tool_name']}({json.dumps(a)})")
        lines.append("")
    lines.append("If these fail, try a fresh approach then call escalate_to_human.")
    return "\n".join(lines)


def _build_prompt(incident: Incident, history: list,
                  rag_ctx: str, memory: dict,
                  post_remediation: bool = False) -> list:
    if history:
        lines = []
        for h in history:
            r = str(h.get("result") or "")[:250]
            rej = " [REJECTED BY HUMAN]" if h.get("rejected") else ""
            icon = {"EXECUTED": "✅", "FAILED": "❌"}.get(h.get("status", ""), "⏳")
            lines.append(
                f"  {icon} Step {h['attempt_number']}: "
                f"{h['tool_name']}({json.dumps(h.get('tool_args', {}))}) "
                f"→ {r}{rej}"
            )
        hist = "STEPS TAKEN THIS INCIDENT:\n" + "\n".join(lines)
    else:
        hist = "STEPS TAKEN: None yet."

    # After a remediation action, force a verification prompt
    verify_note = ""
    if post_remediation:
        last = history[-1] if history else {}
        verify_note = (
            f"\n⚠️  VERIFICATION REQUIRED: You just ran '{last.get('tool_name','')}'. "
            f"You MUST now verify whether the incident is resolved by checking "
            f"metrics or DB health. If resolved, call resolve_incident. "
            f"If not resolved, continue diagnosing."
        )

    user = f"""CURRENT INCIDENT
ID:          {incident.incident_id}
Service:     {incident.service}
Severity:    {incident.severity}
Description: {incident.description}
Metrics:     {json.dumps(incident.metrics)}

{_format_memory(memory)}

KNOWLEDGE BASE:
{rag_ctx}

{hist}
{verify_note}

Decide your next single action. Do NOT repeat a tool+args combination already used above."""

    return [{"role": "system", "content": BASE_SYSTEM_PROMPT},
            {"role": "user",   "content": user}]


# ── Tool execution ────────────────────────────────────────────────────────────

async def _execute_tool(tool_name: str, tool_args: dict) -> dict:
    clean = {k: v for k, v in tool_args.items() if k != "__destructive__"}
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                f"{GATEWAY_URL}/execute",
                json={"toolName": tool_name, "toolArgs": clean},
            )
            resp.raise_for_status()
            return {"success": True, "result": resp.json()}
    except httpx.TimeoutException:
        return {"success": False, "result": "Action Gateway timed out (45s)."}
    except httpx.ConnectError:
        return {"success": False, "result": "Cannot reach Action Gateway."}
    except Exception as e:
        return {"success": False, "result": f"Error: {e}"}


# ── Approval ─────────────────────────────────────────────────────────────────

def notify_approval(approval_id: int, decision: str) -> bool:
    fut = _pending_approvals.get(approval_id)
    if fut and not fut.done():
        fut.set_result(decision)
        return True
    return False


def notify_result(incident_id: str, result: dict) -> bool:
    return False


async def _wait_for_approval(approval_id: int, timeout: float = 600.0) -> str:
    loop = asyncio.get_event_loop()
    fut: asyncio.Future = loop.create_future()
    _pending_approvals[approval_id] = fut
    try:
        return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
    except asyncio.TimeoutError:
        return "timeout"
    finally:
        _pending_approvals.pop(approval_id, None)


# ── Repetition guard ─────────────────────────────────────────────────────────

def _is_repeat(action: LLMAction, history: list) -> bool:
    """Return True if this exact tool+args was already used in this incident."""
    clean_args = {k: v for k, v in action.args.items() if k != "__destructive__"}
    for h in history:
        prev_args = {k: v for k, v in (h.get("tool_args") or {}).items()
                     if k != "__destructive__"}
        if h["tool_name"] == action.action and prev_args == clean_args:
            return True
    return False


# ── Escalation ───────────────────────────────────────────────────────────────

async def _escalate_to_human(incident: Incident, history: list, reason: str):
    """
    Create a special approval record that the dashboard renders as a
    'Manual Intervention Required' banner instead of a tool approval.
    This gives the user a clear call to action rather than silent failure.
    """
    steps_tried = [
        f"{h['tool_name']}({json.dumps({k:v for k,v in (h.get('tool_args') or {}).items() if k!='__destructive__'})})"
        for h in history if h.get("status") == "EXECUTED"
    ]
    escalation_summary = (
        f"MANUAL INTERVENTION REQUIRED\n"
        f"Reason: {reason}\n"
        f"Steps already tried ({len(steps_tried)}): {', '.join(steps_tried) or 'None'}"
    )

    # Store a special approval record with tool_name = '__escalate__'
    # so the dashboard can render it differently
    rid = await db_manager.add_history_record(
        incident.incident_id, 99,
        "__escalate__", {"reason": reason, "steps_tried": steps_tried},
        escalation_summary
    )
    await db_manager.create_approval(
        rid, incident.incident_id,
        "__escalate__",
        {"reason": reason, "steps_tried": steps_tried,
         "__destructive__": False},
        escalation_summary,
        is_destructive=False
    )
    await db_manager.fail_incident(incident.incident_id)
    print(f"[AEGIS] 🆘 Escalated to human: {reason}")


# ── Main Agent Loop ───────────────────────────────────────────────────────────

async def run_agent_loop(incident_data: dict):
    incident = Incident(**incident_data)
    print(f"\n[AEGIS] ══ {incident.incident_id} | {incident.service} | {incident.severity}")

    await db_manager.create_incident(
        incident.incident_id, incident.description,
        incident.service, incident.severity
    )

    # Memory lookup
    print("[AEGIS] 🔍 Searching incident memory...")
    memory = await db_manager.get_incident_memory(
        incident.service, incident.description
    )
    if memory["found"]:
        print(f"[AEGIS] 💡 Found {len(memory['incidents'])} similar past incident(s)")
    else:
        print("[AEGIS] 📭 No past incidents — fresh investigation")

    rag_ctx = await rag_mod.rag_manager.search(incident.description)
    history: list[dict] = []
    post_remediation = False  # flag to inject verification prompt
    consecutive_repeats = 0

    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"\n[AEGIS] ── Attempt {attempt}/{MAX_ATTEMPTS} "
              f"{'[POST-REMEDIATION VERIFY]' if post_remediation else ''}")

        messages = _build_prompt(
            incident, history, rag_ctx, memory, post_remediation
        )

        # LLM call
        try:
            print("[AEGIS] 🧠 Calling LLM...")
            raw    = await _call_ollama(messages)
            action = _parse_llm(raw)
        except Exception as e:
            print(f"[AEGIS] ❌ LLM error: {e}")
            rid = await db_manager.add_history_record(
                incident.incident_id, attempt,
                "examine_system_metrics", {"service": incident.service},
                f"LLM error: {e}. Retrying."
            )
            await db_manager.update_record_result(
                rid, {"error": str(e)}, False)
            history.append({
                "attempt_number": attempt,
                "tool_name": "examine_system_metrics",
                "tool_args": {}, "thought": f"LLM error: {e}",
                "result": {"error": str(e)},
                "status": "FAILED", "rejected": False,
            })
            await asyncio.sleep(10)
            continue

        print(f"[AEGIS] 💭 {action.thought[:120]}...")
        print(f"[AEGIS] 🔧 → {action.action}({action.args})")

        # ── Terminal: resolved ──────────────────────────────────────────────
        if action.action == "resolve_incident" or action.is_resolved:
            summary = action.args.get("summary", "Incident resolved by AEGIS.")
            print(f"[AEGIS] ✅ RESOLVED: {summary[:100]}")

            # Record the resolution step
            rid = await db_manager.add_history_record(
                incident.incident_id, attempt,
                "resolve_incident", {"summary": summary}, action.thought
            )
            await db_manager.update_record_result(
                rid, {"resolved": True, "summary": summary}, True)

            await db_manager.resolve_incident(incident.incident_id, summary)
            await rag_mod.rag_manager.store_learned_knowledge(
                incident.description, summary, history)
            print("[AEGIS] 💾 Solution stored in memory for future incidents.")
            return

        # ── Terminal: escalate to human ────────────────────────────────────
        if action.action == "escalate_to_human":
            reason = action.args.get("reason", "All automated options exhausted.")
            await _escalate_to_human(incident, history, reason)
            return

        # ── Repetition guard ───────────────────────────────────────────────
        if _is_repeat(action, history):
            consecutive_repeats += 1
            print(f"[AEGIS] ⚠️  Repeat detected ({consecutive_repeats}x): "
                  f"{action.action} with same args already used.")
            if consecutive_repeats >= 2:
                # Force escalation if stuck in a loop
                await _escalate_to_human(
                    incident, history,
                    f"AEGIS is stuck repeating '{action.action}' — "
                    f"automated resolution is not possible. "
                    f"Please review the steps taken and intervene manually."
                )
                return
            # Inject a hint and retry without recording
            history.append({
                "attempt_number": attempt,
                "tool_name": action.action,
                "tool_args": action.args,
                "thought": f"[SKIPPED — duplicate of a previous step]",
                "result": {"skipped": True, "reason": "Duplicate tool+args"},
                "status": "FAILED", "rejected": False,
            })
            continue
        else:
            consecutive_repeats = 0

        # ── Record in DB ───────────────────────────────────────────────────
        record_id = await db_manager.add_history_record(
            incident.incident_id, attempt,
            action.action, action.args, action.thought
        )

        entry = {
            "attempt_number": attempt, "tool_name": action.action,
            "tool_args": action.args, "thought": action.thought,
            "result": None, "status": "PENDING", "rejected": False,
        }

        # ── Safe tools: auto-execute ───────────────────────────────────────
        if action.action in SAFE_TOOLS:
            print("[AEGIS] ✅ Safe tool — executing...")
            result  = await _execute_tool(action.action, action.args)
            success = result.get("success", False)
            await db_manager.update_record_result(record_id, result, success)
            entry.update({"result": result,
                          "status": "EXECUTED" if success else "FAILED"})
            history.append(entry)
            post_remediation = False  # safe tool doesn't need verification prompt
            await asyncio.sleep(1)
            continue

        # ── Destructive tools: approval gate ──────────────────────────────
        approval_id = await db_manager.create_approval(
            record_id, incident.incident_id,
            action.action, action.args, action.thought,
            is_destructive=True
        )
        print(f"[AEGIS] ⚠️  Destructive — awaiting approval #{approval_id}")

        decision = await _wait_for_approval(approval_id)
        print(f"[AEGIS] 👤 Decision: {decision}")

        if decision in ("rejected", "timeout"):
            await db_manager.update_approval_status(approval_id, "REJECTED")
            await db_manager.update_record_result(
                record_id,
                {"rejected": True, "reason": f"Human {decision}."},
                False
            )
            entry.update({"rejected": True, "status": "FAILED",
                          "result": {"rejected": True}})
            history.append(entry)
            post_remediation = False
            continue

        await db_manager.update_approval_status(approval_id, "APPROVED")
        print("[AEGIS] ✅ Approved — executing...")

        result  = await _execute_tool(action.action, action.args)
        success = result.get("success", False)
        await db_manager.update_record_result(record_id, result, success)
        entry.update({"result": result,
                      "status": "EXECUTED" if success else "FAILED"})
        history.append(entry)

        # ── Auto-verification after any successful remediation ─────────
        if success and action.action in DESTRUCTIVE_TOOLS:
            print("[AEGIS] 🔍 Auto-verifying after remediation...")
            await asyncio.sleep(2)  # let simulated state settle

            svc_arg = (action.args.get("service_name")
                       or action.args.get("service")
                       or incident.service)
            verify_result = await _execute_tool(
                "examine_system_metrics", {"service": svc_arg}
            )
            verify_inner = verify_result.get("result", {})
            is_healthy = verify_inner.get("is_healthy", False)
            latency    = float(verify_inner.get("latency_ms", 9999))

            # Record the auto-verify step
            v_rid = await db_manager.add_history_record(
                incident.incident_id, attempt + 0,
                "examine_system_metrics",
                {"service": svc_arg, "_auto_verify": True},
                f"Auto-verification after {action.action}: "
                f"healthy={is_healthy}, latency={latency:.0f}ms"
            )
            await db_manager.update_record_result(v_rid, verify_result, True)
            history.append({
                "attempt_number": attempt,
                "tool_name":      "examine_system_metrics",
                "tool_args":      {"service": svc_arg},
                "thought":        f"Automatic post-remediation verification after {action.action}.",
                "result":         verify_result,
                "status":         "EXECUTED",
                "rejected":       False,
            })

            if is_healthy and latency < 300:
                # Metrics confirm recovery — resolve immediately without asking LLM
                inner_res = verify_result.get("result", {})
                summary = (
                    f"Incident resolved by {action.action}. "
                    f"Post-remediation metrics confirm recovery: "
                    f"latency={latency:.0f}ms, "
                    f"cpu={inner_res.get('cpu_pct', 0):.0f}%, "
                    f"error_rate={inner_res.get('error_rate', 0):.3f}. "
                    f"Service {svc_arg} is healthy."
                )
                await db_manager.resolve_incident(incident.incident_id, summary)
                await rag_mod.rag_manager.store_learned_knowledge(
                    incident.description, summary, history)
                print(f"[AEGIS] ✅ AUTO-RESOLVED after {action.action}!")
                return
            else:
                print(f"[AEGIS] ⚠️  Metrics still degraded after {action.action}. "
                      f"is_healthy={is_healthy}, latency={latency:.0f}ms. Continuing...")
                post_remediation = True
        else:
            post_remediation = True

        await asyncio.sleep(1)

    # Max attempts reached without resolve or escalate_to_human call
    print(f"[AEGIS] ❌ Max attempts for {incident.incident_id} — auto-escalating")
    await _escalate_to_human(
        incident, history,
        "Maximum attempts reached without resolving the incident. "
        "All automated strategies have been exhausted. Manual review required."
    )
