# 🛡️ AEGIS — Autonomous AI Incident Resolution System

> *"An AI Site Reliability Engineer that detects, diagnoses, and fixes production
> incidents autonomously — with a Human-in-the-Loop safety gate."*

**Authors:** Luv Mathur (2022UCP1176) · Nikhil Soni (2022UCP1720)
**Supervisor:** Dr. Girdhari Singh · MNIT Jaipur, Dec 2025

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                      AEGIS SYSTEM                               │
│                                                                 │
│  ┌──────────┐   incidents.new   ┌───────────────────────────┐  │
│  │ Monitor  │──────────────────▶│  Brain (Python/FastAPI)   │  │
│  │ Service  │                   │  ┌─────────────────────┐  │  │
│  └──────────┘                   │  │ FSM + Llama 3 (LLM) │  │  │
│       ▲                         │  │ RAG (Qdrant)        │  │  │
│       │ HTTP health check       │  │ Memory (PostgreSQL) │  │  │
│  ┌────┴──────────┐              │  └─────────────────────┘  │  │
│  │ Telemetry Svc │              └──────────┬────────────────┘  │
│  │ (Spring Boot) │                actions.pending              │  │
│  └───────────────┘                         ▼                   │  │
│                               ┌─────────────────────────┐     │  │
│  ┌────────────────┐           │  Action Gateway (Java)  │     │  │
│  │   Dashboard    │           │  MCP Tools:             │     │  │
│  │  (Streamlit)   │           │  fetch_logs             │     │  │
│  │  • Incidents   │           │  examine_metrics        │     │  │
│  │  • ✅/❌ Gate  │           │  run_sql_query          │     │  │
│  │  • Metrics     │           │  restart_service ⚠️     │     │  │
│  └────────────────┘           │  scale_replicas ⚠️      │     │  │
│          ▲                    │  rollback_deployment ⚠️  │     │  │
│          │ REST API           └──────────┬──────────────┘     │  │
│          └──────────────────────actions.results────────────────┘  │
│                                                                 │
│  Infrastructure: Kafka · Zookeeper · PostgreSQL · Qdrant · Ollama │
└─────────────────────────────────────────────────────────────────┘
```

### The 5 Pillars (Body Metaphor)

| Pillar | Component | Technology |
|--------|-----------|------------|
| 🧠 **Brain** | LLM reasoning + FSM | Python, FastAPI, Llama 3 via Ollama |
| 🫀 **Nervous System** | Event bus | Apache Kafka |
| 🧬 **Memory** | Contextual RAG | Qdrant (vector DB) + sentence-transformers |
| 🤲 **Hands** | Tool execution | Java, Spring Boot (MCP-style) |
| 👀 **Eyes** | Proactive watcher | Python monitor service |

---

## Prerequisites

| Tool | Minimum Version | Check |
|------|----------------|-------|
| Docker Desktop | 24.x | `docker --version` |
| Docker Compose | 2.x (bundled) | `docker compose version` |
| Free RAM | **12 GB** (Llama 3 needs ~5 GB) | — |
| Free Disk | **15 GB** (model + images) | — |

> **⚡ Faster demo?** Edit `.env` and set `OLLAMA_MODEL=llama3.2:3b` (needs only ~2 GB RAM).

---

## Quick Start (First Time)

```bash
# 1. Clone / unzip the project
cd aegis

# 2. Create your environment file
cp .env.example .env

# 3. Start everything — grab a coffee ☕ (first run downloads ~10 GB)
docker compose up --build

# 4. Open the dashboard
open http://localhost:8501
```

That single command starts **10 containers** in the correct dependency order.

---

## Service URLs

| Service | URL | Description |
|---------|-----|-------------|
| **SRE Dashboard** | http://localhost:8501 | Streamlit UI — start here |
| **Brain API** | http://localhost:8000/docs | FastAPI Swagger docs |
| **Telemetry Service** | http://localhost:8081/actuator/health | Spring Boot health |
| **Action Gateway** | http://localhost:8082/actuator/health | Spring Boot health |
| **Qdrant UI** | http://localhost:6333/dashboard | Vector DB browser |
| **Ollama API** | http://localhost:11434 | LLM endpoint |

---

## Running the Demo (Step-by-Step)

### Demo Option A — Full Autonomous Loop (Monitor detects failure)

```bash
# Terminal 1 — start everything
docker compose up

# Wait until you see:
#   [AEGIS Brain] Ready ✅
#   [Monitor] ✅ 00:00:00 | Healthy | 45ms

# Terminal 2 — trigger a failure (simulates slow DB / memory leak)
curl -X POST "http://localhost:8081/admin/simulate-failure?enable=true&latencyMs=2500"

# Watch Terminal 1:
#   [Monitor] ❌ Incident fired! auto-xxxxxxxx
#   [AEGIS] 🚨 Starting agent loop...
#   [AEGIS] 💭 Thought: I should first check system metrics...
#   [AEGIS] 🔧 Action: examine_system_metrics(...)
#   ...

# Open http://localhost:8501 to see the live timeline and approve/reject actions
```

### Demo Option B — Manual Injection via Dashboard

1. Open **http://localhost:8501**
2. In the sidebar, pick a preset (e.g. *"High Latency → Payment Service"*)
3. Click **🚨 Fire Incident**
4. Watch the **Incidents & Timeline** tab update in real time
5. When AEGIS wants to `restart_service`, it pauses at the **⚠️ Human Approval Gate** tab
6. Click **✅ APPROVE** or **❌ REJECT**

### Demo Option C — Manual curl Injection

```bash
curl -X POST http://localhost:8000/incidents/inject \
  -H "Content-Type: application/json" \
  -d '{
    "incident_id": "test-001",
    "description": "Checkout service throwing 500 errors after deployment v2.4.1. Error rate at 35%.",
    "service": "checkout-service",
    "severity": "HIGH",
    "metrics": {"error_rate": 0.35, "latency_ms": 1800}
  }'
```

---

## Useful Commands

```bash
# Start in detached mode (background)
docker compose up -d --build

# Watch Brain logs only
docker compose logs -f brain

# Watch all logs
docker compose logs -f

# Stop everything (keeps data)
docker compose down

# Stop + wipe ALL data (clean slate)
docker compose down -v

# Rebuild just one service after code changes
docker compose up --build brain

# Check Ollama model is loaded
docker compose exec ollama ollama list

# Manually pull a different model (faster for demo)
docker compose exec ollama ollama pull llama3.2:3b

# Connect to PostgreSQL
docker compose exec postgres psql -U aegis -d aegis_prod

# View incident history in DB
docker compose exec postgres psql -U aegis -d aegis_prod \
  -c "SELECT id, status, service, created_at FROM incidents ORDER BY created_at DESC;"

# View all remediation steps
docker compose exec postgres psql -U aegis -d aegis_prod \
  -c "SELECT incident_id, attempt_number, tool_name, status FROM remediation_history ORDER BY id DESC LIMIT 20;"

# View Qdrant collections (knowledge base)
curl http://localhost:6333/collections
```

---

## Project Structure

```
aegis/
├── docker-compose.yml              ← Orchestrates all 10 containers
├── .env.example                    ← Copy to .env and configure
├── infrastructure/
│   └── postgres/
│       └── init.sql                ← DB schema (auto-runs on first start)
├── knowledge_base/
│   └── sample_runbook.txt          ← Indexed into Qdrant for RAG
└── services/
    ├── brain/                      ← Python/FastAPI AI agent
    │   ├── main.py                 ← FastAPI app + lifespan
    │   ├── agent_logic.py          ← FSM + LLM + safety gate
    │   ├── kafka_consumer.py       ← Kafka producer/consumer
    │   ├── rag_manager.py          ← Qdrant + sentence-transformers
    │   ├── db_manager.py           ← PostgreSQL via asyncpg
    │   └── models.py               ← Pydantic schemas
    │
    ├── action-gateway/             ← Java/Spring Boot MCP tool executor
    │   └── src/main/java/com/aegis/gateway/
    │       ├── kafka/
    │       │   └── ActionConsumer.java
    │       ├── model/
    │       │   ├── ActionMessage.java
    │       │   └── ResultMessage.java
    │       └── service/
    │           └── MCPToolService.java  ← All 8 SRE tools
    │
    ├── telemetry-service/          ← Java/Spring Boot failure simulator
    │   └── src/main/java/com/aegis/telemetry/
    │       ├── controller/
    │       │   └── TelemetryController.java
    │       ├── model/
    │       │   └── ServiceMetric.java
    │       └── service/
    │           └── MetricRepository.java
    │
    ├── monitor-service/            ← Python proactive watcher
    │   └── monitor_service.py
    │
    └── dashboard/                  ← Streamlit SRE dashboard
        └── dashboard.py
```

---

## Adding More Knowledge to RAG

Drop any `.txt` or `.md` file into `knowledge_base/` and restart the Brain:

```bash
cp my_runbook.md aegis/knowledge_base/
docker compose restart brain
```

The Brain automatically re-indexes all files on startup if the collection is empty.
To force a re-index after adding files:

```bash
docker compose exec qdrant sh -c \
  "curl -X DELETE http://localhost:6333/collections/runbooks"
docker compose restart brain
```

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Brain keeps restarting | Kafka not ready yet — wait 60s, it retries |
| `ollama list` shows no model | Run `docker compose exec ollama ollama pull llama3` |
| Dashboard shows "Brain: Offline" | Check `docker compose logs brain` for startup errors |
| LLM responses are slow | Switch to `llama3.2:3b` in `.env` (much faster) |
| Telemetry service won't start | Postgres may still be initializing — wait 30s |
| Port conflict on 9092/5432 | Stop local Kafka/Postgres or change ports in `docker-compose.yml` |
| Out of disk space | Run `docker system prune` and `docker volume prune` |

---

## Environment Variables Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_MODEL` | `llama3` | LLM model name |
| `POSTGRES_DB` | `aegis_prod` | Database name |
| `POSTGRES_USER` | `aegis` | DB user |
| `POSTGRES_PASSWORD` | `aegis_secret` | DB password |
| `CHECK_INTERVAL_SECONDS` | `10` | Monitor ping frequency |
| `LATENCY_THRESHOLD_MS` | `500` | Threshold to fire incident |
| `MAX_ATTEMPTS` | `8` | Max FSM iterations per incident |

---

## Key Design Decisions

### Why Kafka instead of direct HTTP?
Kafka **decouples** the Brain (slow LLM reasoning) from the fast data producers.
If the LLM takes 30s to respond, telemetry data isn't lost — it waits in the topic.

### Why RAG instead of fine-tuning?
RAG is **cheaper, safer, and live-updatable**. New runbooks are indexed in seconds;
fine-tuning a model takes hours and bakes internal data into weights permanently.

### Why the Finite State Machine?
The FSM enforces a strict `Understand → Collect → Fix → Verify` order.
This prevents the AI from jumping straight to `restart_service` without evidence — a critical safety property.

### Why Human-in-the-Loop for destructive tools?
`restart_service`, `scale_replicas`, and `rollback_deployment` affect production traffic.
The approval gate ensures a human always has final say on consequential actions.

---

## Expected Performance Targets

| Metric | Target |
|--------|--------|
| MTTR reduction (recurring incidents) | > 50% |
| Autonomous resolution rate | 30–40% of routine incidents |
| RAG diagnostic accuracy | > 80% on known patterns |
| Incident detection lag | < 30 seconds (monitor interval) |
