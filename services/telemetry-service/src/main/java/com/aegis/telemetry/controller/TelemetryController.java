package com.aegis.telemetry.controller;

import com.aegis.telemetry.model.ServiceMetric;
import com.aegis.telemetry.service.MetricRepository;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;

@RestController
public class TelemetryController {

    @Autowired
    private MetricRepository metricRepository;

    @Value("${app.simulate-failure:false}")
    private boolean simulateFailure;

    @Value("${app.failure-latency-ms:2000}")
    private long failureLatencyMs;

    private final AtomicBoolean failureMode = new AtomicBoolean(false);
    private final Random random = new Random();

    // ── Health endpoint (watched by Monitor Service) ───────────────────────

    @GetMapping("/actuator/health")
    public Map<String, Object> health() throws InterruptedException {
        if (failureMode.get() || simulateFailure) {
            // Simulate slow response
            Thread.sleep(failureLatencyMs);
            return Map.of(
                "status", "DOWN",
                "details", Map.of("cause", "Simulated failure mode active")
            );
        }
        return Map.of("status", "UP");
    }

    // ── Metrics endpoint ──────────────────────────────────────────────────

    @GetMapping("/metrics")
    public Map<String, Object> getMetrics() {
        boolean failing = failureMode.get() || simulateFailure;
        return Map.of(
            "service", "telemetry-service",
            "cpu_pct",    failing ? 85 + random.nextDouble() * 10 : 20 + random.nextDouble() * 15,
            "ram_pct",    failing ? 80 + random.nextDouble() * 15 : 40 + random.nextDouble() * 20,
            "latency_ms", failing ? 1500 + random.nextDouble() * 1000 : 50 + random.nextDouble() * 100,
            "error_rate", failing ? 0.25 + random.nextDouble() * 0.3 : random.nextDouble() * 0.02,
            "is_healthy", !failing
        );
    }

    @GetMapping("/metrics/history")
    public List<ServiceMetric> getHistory(@RequestParam(defaultValue = "30") int limit) {
        return metricRepository.findRecentByService("telemetry-service", limit);
    }

    // ── Failure simulation toggle ─────────────────────────────────────────

    @PostMapping("/admin/simulate-failure")
    public Map<String, Object> triggerFailure(
            @RequestParam(defaultValue = "true") boolean enable,
            @RequestParam(defaultValue = "2000") long latencyMs) {
        failureMode.set(enable);
        if (enable) failureLatencyMs = latencyMs;
        String msg = enable ? "💥 Failure simulation ENABLED" : "✅ Failure simulation DISABLED";
        System.out.println("[Telemetry] " + msg + " (latency=" + latencyMs + "ms)");
        return Map.of("failureMode", enable, "latencyMs", latencyMs, "message", msg);
    }

    @GetMapping("/admin/status")
    public Map<String, Object> getStatus() {
        return Map.of(
            "failureMode", failureMode.get(),
            "simulateFailureFromConfig", simulateFailure
        );
    }

    // ── Periodic metric recording to PostgreSQL ───────────────────────────

    @Scheduled(fixedDelay = 10000)
    public void recordMetrics() {
        boolean failing = failureMode.get() || simulateFailure;
        ServiceMetric m = new ServiceMetric();
        m.setServiceName("telemetry-service");
        m.setCpuPct(failing ? 85 + random.nextDouble() * 10 : 20 + random.nextDouble() * 15);
        m.setRamPct(failing ? 80 + random.nextDouble() * 15 : 40 + random.nextDouble() * 20);
        m.setLatencyMs(failing ? 1500 + random.nextDouble() * 500 : 50 + random.nextDouble() * 100);
        m.setErrorRate(failing ? 0.3 + random.nextDouble() * 0.3 : random.nextDouble() * 0.02);
        m.setIsHealthy(!failing);
        metricRepository.save(m);
    }
}
