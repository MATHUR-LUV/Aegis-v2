package com.aegis.gateway.service;

import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

import java.util.*;
import java.util.concurrent.ConcurrentHashMap;

/**
 * MCPToolService — AEGIS "Hands"
 *
 * Key design: tools return INCIDENT-CONSISTENT simulated data so the LLM
 * can actually reason to a conclusion.
 *
 * State machine per service:
 *   DEGRADED  → first examine/fetch calls return bad metrics
 *   RESTARTED → after restart_service, metrics return healthy → LLM resolves
 *   SCALED    → after scale_replicas, load metrics normalise
 *   ROLLED    → after rollback, error rate drops
 */
@Service
public class MCPToolService {

    private final JdbcTemplate jdbc;
    private final RestTemplate restTemplate = new RestTemplate();
    private final Random random = new Random();

    // Track remediation state per service so subsequent metric checks
    // reflect whether a fix was applied
    private final Map<String, String> serviceState = new ConcurrentHashMap<>();
    // DEGRADED | RESTARTED | SCALED | ROLLED_BACK

    @Value("${app.telemetry-service-url:http://telemetry-service:8081}")
    private String telemetryUrl;

    public MCPToolService(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    // ── Dispatcher ──────────────────────────────────────────────────────────

    public Map<String, Object> executeTool(String toolName, JsonNode args) {
        try {
            return switch (toolName) {
                case "fetch_logs"             -> fetchLogs(args);
                case "examine_system_metrics" -> examineMetrics(args);
                case "analyze_error_logs"     -> analyzeErrors(args);
                case "checkDatabaseHealth"    -> checkDbHealth();
                case "run_sql_query"          -> runSql(args);
                case "restart_service"        -> restartService(args);
                case "scale_replicas"         -> scaleReplicas(args);
                case "rollback_deployment"    -> rollbackDeployment(args);
                case "resolve_incident"       -> Map.of("resolved", true,
                        "message", "Incident marked resolved.");
                default -> Map.of("error", "Unknown tool: " + toolName);
            };
        } catch (Exception e) {
            return Map.of("error", e.getMessage(), "tool", toolName);
        }
    }

    // ── examine_system_metrics ──────────────────────────────────────────────
    // Returns DEGRADED metrics first; HEALTHY after a remediation action.

    private Map<String, Object> examineMetrics(JsonNode args) {
        String service = str(args, "service", "unknown");

        // If this is the real telemetry-service, fetch live data
        if (service.equals("telemetry-service")) {
            try {
                @SuppressWarnings("unchecked")
                Map<String, Object> live = restTemplate.getForObject(
                        telemetryUrl + "/metrics", Map.class);
                if (live != null) return live;
            } catch (Exception ignored) {}
        }

        // For all other services, return simulated data based on state
        String state = serviceState.getOrDefault(service, "DEGRADED");

        return switch (state) {
            case "RESTARTED", "SCALED", "ROLLED_BACK" -> Map.of(
                    "service",    service,
                    "cpu_pct",    12 + random.nextDouble() * 10,
                    "ram_pct",    35 + random.nextDouble() * 15,
                    "latency_ms", 60  + random.nextDouble() * 80,
                    "error_rate", random.nextDouble() * 0.005,
                    "is_healthy", true,
                    "note", "Metrics have normalised after remediation action."
            );
            default -> Map.of(                // DEGRADED
                    "service",    service,
                    "cpu_pct",    78 + random.nextDouble() * 15,
                    "ram_pct",    85 + random.nextDouble() * 10,
                    "latency_ms", 2800 + random.nextDouble() * 800,
                    "error_rate", 0.20 + random.nextDouble() * 0.25,
                    "is_healthy", false,
                    "note", "Service is degraded. Intervention required."
            );
        };
    }

    // ── fetch_logs ──────────────────────────────────────────────────────────

    private Map<String, Object> fetchLogs(JsonNode args) {
        String service   = str(args, "service",    "unknown");
        String timeRange = str(args, "time_range", "10m");
        String state     = serviceState.getOrDefault(service, "DEGRADED");

        List<String> logs;
        if ("RESTARTED".equals(state) || "SCALED".equals(state) || "ROLLED_BACK".equals(state)) {
            logs = List.of(
                    "[INFO]  Service restarted successfully. Connections re-established.",
                    "[INFO]  Connection pool initialised: 10/100 used",
                    "[INFO]  Response time p99=72ms (normal)",
                    "[INFO]  Health check: PASSING"
            );
        } else {
            String[] errorLines = {
                "[ERROR] Database connection timeout after 5000ms",
                "[WARN]  Connection pool near exhaustion: 95/100 used",
                "[ERROR] java.sql.SQLException: Too many connections",
                "[WARN]  GC pause detected: 1250ms STW — heap at 87%",
                "[ERROR] HTTP 500 on /api/checkout — response took 3200ms",
                "[WARN]  Redis REFUSED — localhost:6379 not reachable",
                "[ERROR] Connection pool exhausted — requests queued: 47",
                "[WARN]  Memory leak suspected — heap grew 200MB in 30min"
            };
            int n = 4 + random.nextInt(4);
            List<String> picked = new ArrayList<>();
            List<String> pool = new ArrayList<>(Arrays.asList(errorLines));
            Collections.shuffle(pool, random);
            for (int i = 0; i < Math.min(n, pool.size()); i++) picked.add(pool.get(i));
            logs = picked;
        }

        System.out.printf("[MCP] fetch_logs(%s, %s) → %d lines%n",
                service, timeRange, logs.size());
        return Map.of("service", service, "time_range", timeRange,
                "log_count", logs.size(), "logs", logs);
    }

    // ── analyze_error_logs ──────────────────────────────────────────────────

    private Map<String, Object> analyzeErrors(JsonNode args) {
        String service = str(args, "service", "unknown");
        String state   = serviceState.getOrDefault(service, "DEGRADED");

        if ("RESTARTED".equals(state) || "SCALED".equals(state) || "ROLLED_BACK".equals(state)) {
            return Map.of(
                    "service", service,
                    "top_errors", List.of(),
                    "recommendation",
                    "No significant errors detected after remediation. Service appears healthy."
            );
        }

        return Map.of(
                "service", service,
                "top_errors", List.of(
                        Map.of("pattern", "Database connection timeout",   "count", 47, "severity", "CRITICAL"),
                        Map.of("pattern", "Connection pool exhaustion",    "count", 31, "severity", "HIGH"),
                        Map.of("pattern", "GC pause > 500ms",              "count", 12, "severity", "HIGH"),
                        Map.of("pattern", "NullPointerException checkout", "count",  8, "severity", "MEDIUM")
                ),
                "recommendation",
                "Connection pool exhaustion is the dominant failure. " +
                "Restarting the service will reset pools. " +
                "If the issue recurs, consider scaling replicas."
        );
    }

    // ── checkDatabaseHealth ─────────────────────────────────────────────────

    private Map<String, Object> checkDbHealth() {
        try {
            Integer count = jdbc.queryForObject(
                    "SELECT count(*) FROM pg_stat_activity", Integer.class);
            Integer max = jdbc.queryForObject(
                    "SELECT setting::int FROM pg_settings WHERE name='max_connections'",
                    Integer.class);
            System.out.printf("[MCP] checkDatabaseHealth → %d/%d connections%n", count, max);
            return Map.of(
                    "status", "UP",
                    "active_connections", count,
                    "max_connections", max,
                    "usage_pct", Math.round(100.0 * count / max)
            );
        } catch (Exception e) {
            return Map.of("status", "DOWN", "error", e.getMessage());
        }
    }

    // ── run_sql_query ────────────────────────────────────────────────────────

    private Map<String, Object> runSql(JsonNode args) {
        String query = str(args, "query", "SELECT 1");
        String upper = query.trim().toUpperCase();
        if (!upper.startsWith("SELECT") && !upper.startsWith("SHOW"))
            return Map.of("error", "SAFETY: Only SELECT statements allowed.");
        try {
            List<Map<String, Object>> rows = jdbc.queryForList(query);
            System.out.printf("[MCP] run_sql_query → %d rows%n", rows.size());
            return Map.of("query", query, "row_count", rows.size(), "rows", rows);
        } catch (Exception e) {
            return Map.of("error", e.getMessage(), "query", query);
        }
    }

    // ── restart_service ──────────────────────────────────────────────────────

    private Map<String, Object> restartService(JsonNode args) {
        String svc = str(args, "service_name", str(args, "service", "unknown"));
        System.out.printf("[MCP] restart_service(%s)%n", svc);

        // Mark service as restarted so metric checks return healthy data
        serviceState.put(svc, "RESTARTED");

        // Also heal the actual telemetry service if it was in failure mode
        try {
            restTemplate.postForObject(
                    telemetryUrl + "/admin/simulate-failure?enable=false",
                    null, String.class);
        } catch (Exception ignored) {}

        return Map.of(
                "service",     svc,
                "action",      "restart",
                "status",      "SUCCESS",
                "downtime_ms", 2800,
                "message",     "Service " + svc + " restarted successfully. " +
                               "Connection pools have been reset. " +
                               "Health checks are now PASSING. " +
                               "Verify with examine_system_metrics to confirm recovery."
        );
    }

    // ── scale_replicas ───────────────────────────────────────────────────────

    private Map<String, Object> scaleReplicas(JsonNode args) {
        String svc   = str(args, "service", "unknown");
        int    count = num(args, "count",   3);
        System.out.printf("[MCP] scale_replicas(%s, %d)%n", svc, count);

        serviceState.put(svc, "SCALED");

        return Map.of(
                "service",          svc,
                "new_replica_count", count,
                "status",           "SUCCESS",
                "message",          "Scaled " + svc + " to " + count + " replicas. " +
                                    "Load is now distributed. Latency should normalise. " +
                                    "Verify with examine_system_metrics to confirm recovery."
        );
    }

    // ── rollback_deployment ──────────────────────────────────────────────────

    private Map<String, Object> rollbackDeployment(JsonNode args) {
        String depId = str(args, "deployment_id", "latest");
        System.out.printf("[MCP] rollback_deployment(%s)%n", depId);

        // Mark all services as rolled back
        serviceState.put("order-service",   "ROLLED_BACK");
        serviceState.put("checkout-service","ROLLED_BACK");
        serviceState.put("payment-service", "ROLLED_BACK");
        serviceState.put(depId,             "ROLLED_BACK");

        return Map.of(
                "deployment_id",  depId,
                "rolled_back_to", "previous-stable",
                "status",         "SUCCESS",
                "message",        "Rolled back to last stable version. " +
                                  "Error rate is dropping. " +
                                  "Verify with examine_system_metrics to confirm recovery."
        );
    }

    // ── Helpers ───────────────────────────────────────────────────────────────

    private String str(JsonNode node, String key, String def) {
        if (node == null || !node.has(key) || node.get(key).isNull()) return def;
        return node.get(key).asText(def);
    }

    private int num(JsonNode node, String key, int def) {
        if (node == null || !node.has(key) || node.get(key).isNull()) return def;
        return node.get(key).asInt(def);
    }
}
