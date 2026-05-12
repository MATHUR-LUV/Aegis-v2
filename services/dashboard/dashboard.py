"""
AEGIS — Real-Time Incident Command Center
• Safe/diagnostic tools execute automatically and show their output live
• Only destructive tools (restart/scale/rollback) pause for approval
• Full AI thought trace visible at every step
"""

import os, time, uuid, json
from datetime import datetime, timezone
import requests
import streamlit as st

BRAIN  = os.getenv("BRAIN_API_URL",        "http://brain:8000")
TELURL = os.getenv("TELEMETRY_SERVICE_URL", "http://telemetry-service:8081")
POLL   = 2

st.set_page_config(
    page_title="AEGIS Command Center",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
body, .stApp { background:#0d1117; color:#e6edf3; }
.block-container { padding-top:0.8rem; max-width:1200px; }

.thought-card {
  background:#0d1f36; border-left:4px solid #58a6ff;
  border-radius:6px; padding:12px 16px; margin:6px 0;
  font-size:0.91em; line-height:1.65; color:#c9d1d9;
}
.result-box {
  background:#161b22; border:1px solid #21262d;
  border-radius:4px; padding:10px 14px; margin:4px 0;
  font-family:'Courier New',monospace; font-size:0.8em;
  max-height:220px; overflow-y:auto; white-space:pre-wrap;
  color:#c9d1d9;
}
.step-card {
  background:#161b22; border:1px solid #30363d;
  border-radius:8px; padding:14px 18px; margin:10px 0;
}
.step-card.safe       { border-left:4px solid #3fb950; }
.step-card.destructive{ border-left:4px solid #f85149; }
.step-card.rejected   { border-left:4px solid #8b949e; opacity:0.75; }
.step-card.pending    { border-left:4px solid #d29922; }

.approval-box {
  background:#1a1200; border:2px solid #d29922;
  border-radius:10px; padding:18px 20px; margin:12px 0;
}
.approval-box.destructive {
  background:#160808; border-color:#f85149;
}

.label {
  font-size:0.7em; font-weight:800; letter-spacing:0.09em;
  text-transform:uppercase; margin-bottom:5px; margin-top:10px;
}
.badge {
  display:inline-block; border-radius:12px;
  padding:2px 10px; font-size:0.75em; font-weight:700;
}
.badge-safe       { background:#0d2616; color:#3fb950; }
.badge-destructive{ background:#2d0e0e; color:#f85149; }
.badge-pending    { background:#2d2208; color:#d29922; }
.badge-rejected   { background:#1c1c1c; color:#8b949e; }
.badge-executed   { background:#0d2616; color:#3fb950; }
.badge-failed     { background:#2d0e0e; color:#f85149; }

.problem-box {
  border-radius:8px; padding:14px 18px; margin:10px 0;
  font-size:0.95em; line-height:1.6;
}
.section-hdr {
  color:#8b949e; font-size:0.72em; font-weight:800;
  letter-spacing:0.1em; text-transform:uppercase;
  border-bottom:1px solid #21262d; padding-bottom:4px;
  margin:16px 0 8px 0;
}
.counter-row {
  display:flex; gap:16px; margin:8px 0;
}
.counter-pill {
  background:#161b22; border:1px solid #30363d;
  border-radius:20px; padding:5px 14px; font-size:0.82em;
}
#MainMenu, footer, header { visibility:hidden; }
div[data-testid="stSidebarContent"] { background:#0d1117; }
</style>
""", unsafe_allow_html=True)

# ── Session state ────────────────────────────────────────────────────────────
if "active_id" not in st.session_state:
    st.session_state.active_id = None
if "live" not in st.session_state:
    st.session_state.live = True

# ── Helpers ──────────────────────────────────────────────────────────────────

def api(path, method="GET", payload=None):
    try:
        fn = requests.post if method == "POST" else requests.get
        r = fn(f"{BRAIN}{path}", json=payload, timeout=5)
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


def tel(path, method="GET", params=None):
    try:
        r = requests.request(method, f"{TELURL}{path}", params=params, timeout=4)
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


def ts(t):
    if not t:
        return "—"
    try:
        dt = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S")
    except Exception:
        return str(t)[:8]


def ago(t):
    if not t:
        return ""
    try:
        dt = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        s = int((datetime.now(timezone.utc) - dt).total_seconds())
        return f"{s//60}m {s%60}s ago" if s >= 60 else f"{s}s ago"
    except Exception:
        return ""


SEVERITY_COLOR = {
    "CRITICAL": "#f85149", "HIGH": "#d29922",
    "MEDIUM": "#58a6ff",   "LOW":  "#3fb950",
}

TOOL_ICON = {
    "fetch_logs":             "📋",
    "examine_system_metrics": "📊",
    "analyze_error_logs":     "🔍",
    "checkDatabaseHealth":    "🗄️",
    "run_sql_query":          "💾",
    "restart_service":        "🔄",
    "scale_replicas":         "⚖️",
    "rollback_deployment":    "⏪",
    "resolve_incident":       "✅",
}

SAFE_TOOLS = {
    "fetch_logs", "examine_system_metrics", "analyze_error_logs",
    "checkDatabaseHealth", "run_sql_query",
}

DESTRUCTIVE_TOOLS = {"restart_service", "scale_replicas", "rollback_deployment"}

TOOL_EXPLAIN = {
    "fetch_logs":             "Pulls recent log lines from the service to find errors",
    "examine_system_metrics": "Reads live CPU, RAM, latency and error-rate telemetry",
    "analyze_error_logs":     "Pattern-matches error logs to surface the top failure types",
    "checkDatabaseHealth":    "Checks PostgreSQL connectivity and active connection count",
    "run_sql_query":          "Runs a read-only SQL query to inspect DB state",
    "restart_service":        "⚠️ Gracefully restarts the named microservice (causes brief downtime)",
    "scale_replicas":         "⚠️ Changes the replica count for the named service",
    "rollback_deployment":    "⚠️ Reverts the service to the last known-good deployment",
}

PRESETS = {
    "💥 High Latency — Payment Service": {
        "description": (
            "Payment service p99 latency spiked to 3200ms. Checkout completions "
            "are timing out. Users cannot complete purchases. Possible causes: "
            "slow database query, connection pool exhaustion, or memory pressure."
        ),
        "service": "payment-service",
        "severity": "HIGH",
        "metrics": {"latency_ms": 3200, "error_rate": 0.12, "cpu_pct": 78},
    },
    "🗄️ Database Connection Exhaustion": {
        "description": (
            "All application services returning 'too many connections' errors. "
            "PostgreSQL connection count at max_connections limit. New requests "
            "are being rejected. Services degraded across the board."
        ),
        "service": "postgres",
        "severity": "CRITICAL",
        "metrics": {"connections": 100, "max_connections": 100, "error_rate": 0.45},
    },
    "💾 Memory Leak — Checkout Service": {
        "description": (
            "Checkout service RAM usage climbing from 40% to 95% over 2 hours. "
            "Frequent GC pauses detected. Service will OOMKill within 30 minutes."
        ),
        "service": "checkout-service",
        "severity": "HIGH",
        "metrics": {"ram_pct": 93, "gc_pause_ms": 850, "latency_ms": 1400},
    },
    "🚀 Bad Deployment — Error Rate Spike": {
        "description": (
            "Error rate jumped from 0.3% to 38% immediately after deploying v3.1.2. "
            "NullPointerException at OrderController.java:87. Rollback may be required."
        ),
        "service": "order-service",
        "severity": "HIGH",
        "metrics": {"error_rate": 0.38, "deployment": "v3.1.2", "latency_ms": 2100},
    },
    "📦 Redis Cache Failure": {
        "description": (
            "Redis cache miss rate jumped to 100%. All requests now hitting the database "
            "directly. Database CPU at 91% and climbing. Redis OOM-evicted all keys."
        ),
        "service": "redis-cache",
        "severity": "CRITICAL",
        "metrics": {"cache_hit_rate": 0.0, "db_cpu_pct": 91, "latency_ms": 1800},
    },
    "🌐 API Gateway 503 Errors": {
        "description": (
            "API Gateway returning 503 for 23% of requests. Load balancer health checks "
            "failing on 2 of 3 backend instances. Possible crash or resource exhaustion."
        ),
        "service": "api-gateway",
        "severity": "HIGH",
        "metrics": {"error_rate": 0.23, "healthy_instances": 1, "total_instances": 3},
    },
}


# ════════════════════════════════════════════════════════════════════════════
# SIDEBAR
# ════════════════════════════════════════════════════════════════════════════

with st.sidebar:
    st.markdown("## 🛡️ AEGIS")

    brain_ok = api("/health") is not None
    tel_data  = tel("/actuator/health")
    tel_ok    = tel_data and tel_data.get("status") == "UP"
    c1, c2 = st.columns(2)
    c1.markdown(f"{'🟢' if brain_ok else '🔴'} Brain")
    c2.markdown(f"{'🟢' if tel_ok else '🟡'} Telemetry")

    st.markdown('<div class="section-hdr">Fire Incident</div>',
                unsafe_allow_html=True)

    preset_name = st.selectbox("Scenario", list(PRESETS.keys()),
                               label_visibility="collapsed")
    preset = PRESETS[preset_name]

    # Show preset summary
    sev_col = SEVERITY_COLOR.get(preset["severity"], "#d29922")
    st.markdown(
        f'<div style="background:#161b22;border-radius:6px;padding:10px 12px;'
        f'font-size:0.82em;color:#8b949e;margin:4px 0">'
        f'<b style="color:{sev_col}">{preset["severity"]}</b> · '
        f'<b style="color:#e6edf3">{preset["service"]}</b><br>'
        f'<span style="line-height:1.5">{preset["description"][:120]}...</span>'
        f'</div>', unsafe_allow_html=True
    )

    with st.expander("✏️ Customize", expanded=False):
        custom_desc = st.text_area("Description", value=preset["description"], height=90)
        custom_svc  = st.text_input("Service", value=preset["service"])
        sev_opts    = ["HIGH", "CRITICAL", "MEDIUM", "LOW"]
        custom_sev  = st.selectbox("Severity", sev_opts,
                                   index=sev_opts.index(preset["severity"]))
        use_custom  = True

    # Always fall back to preset if expander not used
    try:
        _ = custom_desc
    except NameError:
        custom_desc = preset["description"]
        custom_svc  = preset["service"]
        custom_sev  = preset["severity"]

    if st.button("🚨 Fire Incident", use_container_width=True, type="primary"):
        iid = f"inc-{uuid.uuid4().hex[:8]}"
        r = api("/incidents/inject", method="POST", payload={
            "incident_id": iid,
            "description": custom_desc,
            "service":     custom_svc,
            "severity":    custom_sev,
            "metrics":     preset["metrics"],
        })
        if r:
            st.session_state.active_id = iid
            st.success(f"✅ Fired `{iid}`")
            time.sleep(0.4)
            st.rerun()
        else:
            st.error("Failed — is the Brain online?")

    st.markdown('<div class="section-hdr">Simulate Failure</div>',
                unsafe_allow_html=True)
    f1, f2 = st.columns(2)
    with f1:
        if st.button("💥 Break", use_container_width=True):
            tel("/admin/simulate-failure", method="POST",
                params={"enable": "true", "latencyMs": 2500})
            st.warning("Failure ON")
    with f2:
        if st.button("💊 Heal", use_container_width=True):
            tel("/admin/simulate-failure", method="POST",
                params={"enable": "false"})
            st.success("Healed!")

    st.markdown('<div class="section-hdr">All Incidents</div>',
                unsafe_allow_html=True)
    all_incs = api("/incidents") or []
    for inc in all_incs[:8]:
        sc = SEVERITY_COLOR.get(inc.get("severity", "HIGH"), "#d29922")
        is_me = inc["id"] == st.session_state.active_id
        st.markdown(
            f'<div style="background:{"#0d1f36" if is_me else "#161b22"};'
            f'border:1px solid {"#58a6ff" if is_me else "#30363d"};'
            f'border-radius:6px;padding:8px 10px;margin:3px 0;font-size:0.82em">'
            f'<span style="color:{sc}">●</span> <b>{inc["id"]}</b><br>'
            f'<span style="color:#8b949e">{inc["service"]} · {inc["status"]}</span>'
            f'</div>', unsafe_allow_html=True
        )
        if not is_me and st.button("Watch", key=f"w_{inc['id']}",
                                   use_container_width=True):
            st.session_state.active_id = inc["id"]
            st.rerun()

    st.divider()
    st.session_state.live = st.toggle("⚡ Live refresh (2s)", value=st.session_state.live)


# ════════════════════════════════════════════════════════════════════════════
# MAIN — Welcome or Command Console
# ════════════════════════════════════════════════════════════════════════════

if not st.session_state.active_id:
    st.markdown("# 🛡️ AEGIS — Incident Command Center")
    st.markdown(
        "Choose a scenario from the sidebar and click **🚨 Fire Incident** to watch "
        "the AI work in real time."
    )
    st.markdown("---")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown("**1️⃣ Fire**\n\nPick a scenario and fire it. AEGIS wakes up immediately.")
    with c2:
        st.markdown("**2️⃣ Watch**\n\nSafe diagnostic tools run automatically. See every log, metric and query result live.")
    with c3:
        st.markdown("**3️⃣ Approve**\n\nOnly destructive actions (restart/scale/rollback) pause here for your go-ahead.")
    with c4:
        st.markdown("**4️⃣ Learn**\n\nAEGIS writes a resolution summary and stores it as a learned runbook for next time.")
    st.stop()

# ── Load incident ────────────────────────────────────────────────────────────
incident = None
for i in (api("/incidents") or []):
    if i["id"] == st.session_state.active_id:
        incident = i
        break

inc_id = st.session_state.active_id  # used throughout the page

if not incident:
    st.info("⏳ Waiting for AEGIS to register the incident...")
    if st.session_state.live:
        time.sleep(POLL); st.rerun()
    st.stop()

history  = api(f"/incidents/{incident['id']}/history") or []
pendings = [p for p in (api("/approvals/pending") or [])
            if p["incident_id"] == incident["id"]]

# Detect escalation: either a pending approval OR already in history
escalation_in_history = next(
    (h for h in history if h.get("tool_name") == "__escalate__"), None
)
escalation_pending = next(
    (p for p in pendings if p.get("tool_name") == "__escalate__"), None
)

sev_col   = SEVERITY_COLOR.get(incident.get("severity", "HIGH"), "#d29922")
status    = incident["status"]

# ── Incident header ──────────────────────────────────────────────────────────
STATUS_LABELS = {
    "OPEN":        ("🔵", "#58a6ff", "OPEN"),
    "IN_PROGRESS": ("⚙️", "#d29922", "IN PROGRESS"),
    "RESOLVED":    ("✅", "#3fb950", "RESOLVED"),
    "FAILED":      ("❌", "#f85149", "MAX ATTEMPTS REACHED - HUMAN INTERVENTION REQUIRED"),
}
s_icon, s_col, s_label = STATUS_LABELS.get(status, ("❔","#8b949e", status))

st.markdown(
    f'<div style="display:flex;align-items:flex-start;gap:14px;'
    f'background:#161b22;border-radius:10px;padding:16px 20px;margin-bottom:4px">'
    f'<div style="font-size:2em;line-height:1">🚨</div>'
    f'<div style="flex:1">'
    f'<div style="font-size:1.25em;font-weight:700;color:{sev_col}">'
    f'{incident["id"]}</div>'
    f'<div style="font-size:0.83em;color:#8b949e;margin-top:2px">'
    f'Service: <b style="color:#e6edf3">{incident["service"]}</b> &nbsp;·&nbsp; '
    f'Severity: <b style="color:{sev_col}">{incident.get("severity","?")}</b> &nbsp;·&nbsp; '
    f'Started: {ts(incident["created_at"])} &nbsp;·&nbsp; {ago(incident["created_at"])}'
    f'</div></div>'
    f'<div style="text-align:right">'
    f'<div style="font-size:1.1em;color:{s_col}">{s_icon} {s_label}</div>'
    f'</div></div>',
    unsafe_allow_html=True
)

# ── Problem description ──────────────────────────────────────────────────────
st.markdown(
    f'<div class="problem-box" '
    f'style="background:#0d1117;border-left:5px solid {sev_col}">'
    f'<div class="label" style="color:{sev_col}">🔴 Problem Statement</div>'
    f'{incident["description"]}'
    f'</div>',
    unsafe_allow_html=True
)

# ── Stats row ────────────────────────────────────────────────────────────────
executed = sum(1 for h in history if h.get("status") == "EXECUTED")
rejected = sum(1 for h in history
               if (h.get("result") or {}).get("rejected"))
failed   = sum(1 for h in history
               if h.get("status") == "FAILED" and not (h.get("result") or {}).get("rejected"))

st.markdown(
    f'<div class="counter-row">'
    f'<div class="counter-pill">🔢 Steps: <b>{len(history)}</b></div>'
    f'<div class="counter-pill">✅ Executed: <b>{executed}</b></div>'
    f'<div class="counter-pill">⊘ Rejected: <b>{rejected}</b></div>'
    f'<div class="counter-pill">❌ Failed: <b>{failed}</b></div>'
    f'</div>',
    unsafe_allow_html=True
)


# ── Incident Memory Panel ────────────────────────────────────────────────────
import urllib.parse as _urlparse
_desc_encoded = _urlparse.quote(incident['description'][:200])
mem_data = api(f"/memory/similar?service={incident['service']}&description={_desc_encoded}")
if mem_data and mem_data.get("found"):
    st.markdown('<div class="section-hdr">🧠 Incident Memory — AEGIS Remembered This</div>',
                unsafe_allow_html=True)
    past = mem_data.get("incidents", [])
    st.markdown(
        f'<div style="background:#0d1f36;border:1px solid #388bfd;border-radius:8px;'
        f'padding:14px 18px;margin:8px 0">'
        f'<div style="color:#58a6ff;font-weight:700;margin-bottom:8px">'
        f'💡 Found {len(past)} similar past incident(s). AEGIS tried the proven solution first.</div>',
        unsafe_allow_html=True
    )
    for pi in past:
        sim_pct = int(pi.get("sim_score", 0) * 100)
        sim_col = "#3fb950" if sim_pct >= 60 else "#d29922" if sim_pct >= 30 else "#8b949e"
        # Build steps HTML without backslashes inside f-string expressions
        steps_html = ""
        for s in pi.get("steps", []):
            tool_name = s["tool_name"]
            tool_args = {k: v for k, v in (s.get("tool_args") or {}).items()
                         if k != "__destructive__"}
            args_str = json.dumps(tool_args)
            steps_html += (
                '<div style="font-family:monospace;font-size:0.8em;background:#0d1117;'
                'padding:3px 8px;border-radius:3px;margin:2px 0;color:#c9d1d9">'
                f'→ {tool_name}({args_str})</div>'
            )
        steps_label = '<div style="font-size:0.78em;color:#8b949e;margin-bottom:4px">Proven steps:</div>'
        steps_section = (steps_label + steps_html) if pi.get("steps") else ""
        inc_desc = pi["description"][:120]
        inc_summary = pi.get("summary", "")
        inc_id = pi["incident_id"]
        inc_html = (
            '<div style="margin:8px 0;padding:10px;background:#161b22;border-radius:6px">'
            '<div style="display:flex;justify-content:space-between;margin-bottom:6px">'
            f'<b style="font-size:0.9em">{inc_id}</b>'
            f'<span style="color:{sim_col};font-size:0.8em;font-weight:700">{sim_pct}% similar</span>'
            '</div>'
            f'<div style="color:#8b949e;font-size:0.82em;margin-bottom:6px">{inc_desc}...</div>'
            f'<div style="color:#3fb950;font-size:0.8em;margin-bottom:6px">✅ Resolution: {inc_summary}</div>'
            + steps_section
            + '</div>'
        )
        st.markdown(inc_html, unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

elif mem_data and not mem_data.get("found"):
    st.markdown('<div class="section-hdr">🧠 Incident Memory</div>',
                unsafe_allow_html=True)
    st.markdown(
        '<div style="background:#161b22;border:1px solid #30363d;border-radius:8px;'
        'padding:12px 18px;margin:8px 0;color:#8b949e;font-size:0.88em">'
        '📭 No similar past incidents found. AEGIS is investigating from scratch. '
        'This solution will be stored for future use once resolved.'
        '</div>',
        unsafe_allow_html=True
    )


# ── ESCALATION BANNER (from history, when FAILED) ────────────────────────────
# Already handled in the outcome panel below.

# ── APPROVAL GATE — shown prominently above trace ────────────────────────────
# Show for IN_PROGRESS (pending approvals) OR FAILED (escalation already in history)
_show_gate = (pendings and status == "IN_PROGRESS") or              (status == "FAILED" and escalation_in_history and not escalation_pending)
if _show_gate and pendings:
    st.markdown("---")
    for appr in pendings:
        raw_args   = appr.get("tool_args") or {}
        clean_args = {k: v for k, v in raw_args.items() if k != "__destructive__"}
        tool       = appr["tool_name"]

        # ── Escalation banner (not a tool approval — a call for human help) ──
        if tool == "__escalate__":
            reason     = raw_args.get("reason", "Unknown reason")
            steps_list = raw_args.get("steps_tried", [])
            steps_html = "".join(
                f'<div style="font-family:monospace;font-size:0.82em;'
                f'background:#0d1117;padding:3px 8px;border-radius:3px;'
                f'margin:2px 0;color:#c9d1d9">→ {s}</div>'
                for s in steps_list
            ) if steps_list else '<div style="color:#8b949e;font-size:0.82em">None recorded</div>'
            st.markdown(
                '<div style="background:#1c0505;border:2px solid #f85149;'
                'border-radius:10px;padding:20px 22px;margin:12px 0">'
                '<div style="color:#f85149;font-size:1.1em;font-weight:800;margin-bottom:10px">'
                '🆘 AEGIS Needs Your Help — Manual Intervention Required'
                '</div>'
                f'<div style="color:#e6edf3;font-size:0.92em;margin-bottom:14px">'
                f'{reason}</div>'
                '<div style="color:#8b949e;font-size:0.78em;font-weight:700;'
                'text-transform:uppercase;letter-spacing:0.08em;margin-bottom:6px">'
                'Automated steps already tried:</div>'
                + steps_html +
                '</div>',
                unsafe_allow_html=True
            )
            st.markdown("**What you can do:**")
            c1, c2, c3 = st.columns(3)
            with c1:
                if st.button("🔄 Retry Incident", key=f"retry_{appr['id']}",
                             use_container_width=True, type="primary"):
                    iid = f"inc-{uuid.uuid4().hex[:8]}"
                    api("/incidents/inject", method="POST", payload={
                        "incident_id": iid,
                        "description": incident["description"],
                        "service":     incident["service"],
                        "severity":    incident["severity"],
                        "metrics":     {},
                    })
                    st.session_state.active_id = iid
                    st.rerun()
            with c2:
                if st.button("💥 Simulate Fix & Close",
                             key=f"close_{appr['id']}", use_container_width=True):
                    api(f"/approvals/{appr['id']}/decide",
                        method="POST", payload={"decision": "approved"})
                    st.rerun()
            with c3:
                st.markdown(
                    '<div style="color:#8b949e;font-size:0.78em;padding-top:8px">'
                    'Fix the underlying issue manually, then click Simulate Fix to close.</div>',
                    unsafe_allow_html=True
                )
            st.markdown("---")
            continue  # don't render normal approval UI for this
        icon       = TOOL_ICON.get(tool, "🔧")
        explain    = TOOL_EXPLAIN.get(tool, "")
        is_destr   = tool in DESTRUCTIVE_TOOLS

        banner_bg  = "#160808" if is_destr else "#1a1200"
        banner_bc  = "#f85149" if is_destr else "#d29922"
        warn_text  = "⚠️ DESTRUCTIVE — will affect live traffic" if is_destr \
                     else "🔍 Remediation action"

        st.markdown(
            f'<div style="background:{banner_bg};border:2px solid {banner_bc};'
            f'border-radius:10px;padding:18px 20px;margin:10px 0">'
            f'<div style="color:{banner_bc};font-size:0.72em;font-weight:800;'
            f'letter-spacing:0.1em;text-transform:uppercase;margin-bottom:10px">'
            f'⏳ PAUSED — WAITING FOR YOUR APPROVAL &nbsp;·&nbsp; {warn_text}'
            f'</div>'
            f'<div style="font-size:1.15em;font-weight:700;margin-bottom:6px">'
            f'{icon} <code style="background:#21262d;padding:3px 10px;'
            f'border-radius:5px">{tool}</code>'
            f'</div>'
            f'<div style="color:#8b949e;font-size:0.85em;margin-bottom:10px">'
            f'{explain}'
            f'</div>',
            unsafe_allow_html=True
        )

        st.markdown(
            f'<div class="label" style="color:#8b949e">⚙️ Parameters</div>'
            f'<div class="result-box">{json.dumps(clean_args, indent=2)}</div>',
            unsafe_allow_html=True
        )

        st.markdown(
            f'<div class="label" style="color:#58a6ff">💭 Why AEGIS wants to do this</div>'
            f'<div class="thought-card">{appr.get("thought","")}</div>',
            unsafe_allow_html=True
        )

        st.markdown('</div>', unsafe_allow_html=True)

        ca, cb = st.columns(2)
        with ca:
            if st.button(
                f"✅  APPROVE — Run {tool}",
                key=f"appr_{appr['id']}",
                use_container_width=True,
                type="primary",
            ):
                api(f"/approvals/{appr['id']}/decide",
                    method="POST", payload={"decision": "approved"})
                st.rerun()
        with cb:
            if st.button(
                f"❌  REJECT — Try a different approach",
                key=f"rej_{appr['id']}",
                use_container_width=True,
            ):
                api(f"/approvals/{appr['id']}/decide",
                    method="POST", payload={"decision": "rejected"})
                st.rerun()

        st.markdown(
            f'<div style="color:#8b949e;font-size:0.78em;margin-top:4px">'
            f'Approval #{appr["id"]} · requested {ago(appr["created_at"])}'
            f'</div>',
            unsafe_allow_html=True
        )
    st.markdown("---")

# ── Step-by-step reasoning trace ─────────────────────────────────────────────
st.markdown(
    '<div class="section-hdr">🧠 AI Reasoning Trace — Every Step</div>',
    unsafe_allow_html=True
)

if not history:
    if status == "IN_PROGRESS":
        st.markdown(
            '<div style="color:#d29922;background:#2d2208;border-radius:6px;'
            'padding:12px 16px;font-size:0.9em">'
            '⏳ AEGIS is initialising — waiting for first step...'
            '</div>', unsafe_allow_html=True
        )
    else:
        st.info("No steps recorded.")
else:
    for step in history:
        tool      = step.get("tool_name", "?")
        # Skip internal system/escalation steps — shown in the banner above
        if tool in ("__escalate__", "resolve_incident"):
            continue
        args      = step.get("tool_args") or {}
        clean_a   = {k: v for k, v in args.items() if k != "__destructive__"}
        thought   = step.get("thought", "")
        result    = step.get("result")
        step_st   = step.get("status", "PENDING")
        attempt   = step.get("attempt_number", "?")
        icon      = TOOL_ICON.get(tool, "🔧")
        is_rej    = (result or {}).get("rejected", False)
        is_destr  = tool in DESTRUCTIVE_TOOLS
        is_safe   = tool in SAFE_TOOLS
        explain   = TOOL_EXPLAIN.get(tool, "")

        # Card class and badge
        if is_rej:
            card_cls = "step-card rejected"
            badge    = '<span class="badge badge-rejected">⊘ REJECTED BY YOU</span>'
        elif step_st == "EXECUTED":
            card_cls = "step-card safe" if is_safe else "step-card destructive"
            badge    = '<span class="badge badge-executed">✓ EXECUTED</span>'
        elif step_st == "FAILED":
            card_cls = "step-card rejected"
            badge    = '<span class="badge badge-failed">✗ FAILED</span>'
        elif step_st == "PENDING":
            card_cls = "step-card pending"
            badge    = '<span class="badge badge-pending">⏳ AWAITING APPROVAL</span>'
        else:
            card_cls = "step-card"
            badge    = ""

        auto_tag = (
            '<span style="background:#0d2616;color:#3fb950;font-size:0.7em;'
            'padding:1px 7px;border-radius:10px;margin-left:6px">'
            'AUTO-EXECUTED</span>'
        ) if is_safe and step_st == "EXECUTED" else ""

        appr_tag = (
            '<span style="background:#2d0e0e;color:#f85149;font-size:0.7em;'
            'padding:1px 7px;border-radius:10px;margin-left:6px">'
            '⚠ REQUIRED APPROVAL</span>'
        ) if is_destr else ""

        st.markdown(f'<div class="{card_cls}">', unsafe_allow_html=True)

        # Header row
        st.markdown(
            f'<div style="display:flex;align-items:center;'
            f'justify-content:space-between;margin-bottom:10px">'
            f'<div style="font-weight:700;font-size:1em">'
            f'Step {attempt} &nbsp;{icon}&nbsp;'
            f'<code style="background:#21262d;padding:2px 8px;'
            f'border-radius:4px">{tool}</code>'
            f'{auto_tag}{appr_tag}'
            f'</div>'
            f'{badge}'
            f'</div>',
            unsafe_allow_html=True
        )

        # What this tool does
        if explain:
            st.markdown(
                f'<div style="color:#8b949e;font-size:0.83em;'
                f'margin-bottom:8px">ℹ️ {explain}</div>',
                unsafe_allow_html=True
            )

        # AI Reasoning
        if thought:
            st.markdown(
                f'<div class="label" style="color:#58a6ff">💭 AI Reasoning</div>'
                f'<div class="thought-card">{thought}</div>',
                unsafe_allow_html=True
            )

        # Parameters
        if clean_a:
            st.markdown(
                f'<div class="label" style="color:#8b949e">⚙️ Parameters passed to tool</div>'
                f'<div class="result-box">{json.dumps(clean_a, indent=2)}</div>',
                unsafe_allow_html=True
            )

        # Result / Output
        if is_rej:
            st.markdown(
                '<div style="color:#8b949e;font-style:italic;font-size:0.85em;'
                'padding:6px 2px">You rejected this action. AEGIS will try a '
                'different approach in the next step.</div>',
                unsafe_allow_html=True
            )
        elif result:
            success     = result.get("success", True)
            inner       = result.get("result", result)
            result_str  = json.dumps(inner, indent=2) if isinstance(inner, (dict, list)) \
                          else str(inner)
            res_col     = "#3fb950" if success else "#f85149"
            res_label   = "✅ Tool Output" if success else "❌ Tool Error / Output"

            st.markdown(
                f'<div class="label" style="color:{res_col}">{res_label}</div>'
                f'<div class="result-box">{result_str}</div>',
                unsafe_allow_html=True
            )

        st.markdown('</div>', unsafe_allow_html=True)  # close step-card

# ── Outcome Panel — AI-generated explanation ─────────────────────────────────
if status in ("RESOLVED", "FAILED"):
    # Fetch AI explanation (cached in session state to avoid re-calling LLM)
    cache_key = f"explanation_{inc_id}"
    if cache_key not in st.session_state:
        with st.spinner("🧠 Generating AI outcome explanation..."):
            exp_data = api(f"/incidents/{inc_id}/explanation")
            st.session_state[cache_key] = exp_data
    exp_data = st.session_state.get(cache_key) or {}
    explanation = exp_data.get("explanation", "")

    if status == "RESOLVED":
        # ── Success panel ──────────────────────────────────────────────────
        st.markdown(
            f'<div style="background:#0d2616;border:2px solid #3fb950;'
            f'border-radius:10px;padding:20px 22px;margin:14px 0">'
            f'<div style="color:#3fb950;font-weight:800;font-size:1.1em;margin-bottom:4px">'
            f'✅ Incident Fully Resolved</div>'
            f'<div style="color:#8b949e;font-size:0.78em;margin-bottom:14px">'
            f'Resolved at {ts(incident.get("resolved_at"))} · '
            f'{executed} tool(s) executed · {rejected} step(s) rejected by you</div>'
            f'<div style="background:#061a0e;border-radius:6px;padding:12px 16px;'
            f'margin-bottom:10px;font-size:0.88em;font-weight:700;color:#3fb950">'
            f'📋 Resolution Summary</div>'
            f'<div style="font-size:0.9em;line-height:1.7;color:#c9d1d9;'
            f'white-space:pre-wrap;margin-bottom:10px">{incident.get("summary","")}</div>'
            f'</div>',
            unsafe_allow_html=True
        )
        if explanation:
            st.markdown(
                f'<div style="background:#0d2616;border:1px solid #238636;'
                f'border-radius:10px;padding:18px 22px;margin:8px 0">'
                f'<div style="color:#3fb950;font-weight:700;margin-bottom:10px">'
                f'🤖 AI Incident Analysis</div>'
                f'<div style="font-size:0.88em;line-height:1.75;color:#c9d1d9;'
                f'white-space:pre-wrap">{explanation}</div>'
                f'</div>',
                unsafe_allow_html=True
            )

    elif status == "FAILED":
        # Show escalation banner — either from pending or already-decided history record
        esc_data = escalation_pending or escalation_in_history
        raw_args  = (esc_data.get("tool_args") or {}) if esc_data else {}
        # tool_args may be stored as string in history records
        if isinstance(raw_args, str):
            try:
                import json as _j; raw_args = _j.loads(raw_args)
            except Exception: raw_args = {}
        reason     = raw_args.get("reason", "All automated strategies exhausted.")
        steps_list = raw_args.get("steps_tried", [])
        steps_html = "".join(
            f'<div style="font-family:monospace;font-size:0.82em;'
            f'background:#0d1117;padding:3px 8px;border-radius:3px;'
            f'margin:2px 0;color:#c9d1d9">→ {s}</div>'
            for s in steps_list
        ) or '<div style="color:#8b949e;font-size:0.82em">No steps recorded.</div>'

        st.markdown(
            '<div style="background:#1c0505;border:2px solid #f85149;'
            'border-radius:10px;padding:20px 22px;margin:12px 0">'
            '<div style="color:#f85149;font-size:1.1em;font-weight:800;margin-bottom:10px">'
            '🆘 AEGIS Needs Your Help — Manual Intervention Required'
            '</div>'
            f'<div style="color:#e6edf3;font-size:0.92em;margin-bottom:14px">{reason}</div>'
            '<div style="color:#8b949e;font-size:0.78em;font-weight:700;'
            'text-transform:uppercase;letter-spacing:0.08em;margin-bottom:6px">'
            'Automated steps already tried:</div>'
            + steps_html +
            '</div>',
            unsafe_allow_html=True
        )

        # Action buttons
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("🔄 Retry Incident", key=f"retry_hist_{inc_id}",
                         use_container_width=True, type="primary"):
                iid = f"inc-{uuid.uuid4().hex[:8]}"
                api("/incidents/inject", method="POST", payload={
                    "incident_id": iid,
                    "description": incident["description"],
                    "service":     incident["service"],
                    "severity":    incident["severity"],
                    "metrics":     {},
                })
                st.session_state.active_id = iid
                st.rerun()
        with c2:
            st.markdown(
                '<div style="color:#8b949e;font-size:0.78em;padding-top:8px">'
                'Manually fix the underlying issue, then retry.</div>',
                unsafe_allow_html=True
            )
        with c3:
            st.markdown(
                '<div style="color:#8b949e;font-size:0.78em;padding-top:8px">'
                f'Total steps attempted: {len([h for h in history if not h.get("tool_name","").startswith("__")])}</div>',
                unsafe_allow_html=True
            )

        if explanation:
            st.markdown(
                f'<div style="background:#1c0505;border:1px solid #6e1a1a;'
                f'border-radius:10px;padding:18px 22px;margin:8px 0">'
                f'<div style="color:#f85149;font-weight:700;margin-bottom:10px">'
                f'🤖 AI Failure Analysis & Manual Steps</div>'
                f'<div style="font-size:0.88em;line-height:1.75;color:#c9d1d9;'
                f'white-space:pre-wrap">{explanation}</div>'
                f'</div>',
                unsafe_allow_html=True
            )

elif status == "IN_PROGRESS":
    pending_cnt = len(pendings)
    msg = (
        f"⏳ Waiting for your approval on {pending_cnt} action(s) above."
        if pending_cnt
        else "⚙️ AEGIS is thinking — next step incoming..."
    )
    st.markdown(
        f'<div style="background:#161b22;border-radius:6px;'
        f'padding:10px 16px;margin:8px 0;color:#d29922;font-size:0.88em">'
        f'{msg} &nbsp;|&nbsp; {len(history)} step(s) so far'
        f'</div>',
        unsafe_allow_html=True
    )

# ── Auto-refresh only while active ────────────────────────────────────────────
# Refresh on IN_PROGRESS, and also on FAILED until escalation approval is resolved
if st.session_state.live and status in ("IN_PROGRESS", "FAILED"):
    time.sleep(POLL)
    st.rerun()
