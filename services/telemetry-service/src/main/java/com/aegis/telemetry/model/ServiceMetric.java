package com.aegis.telemetry.model;

import jakarta.persistence.*;
import java.time.Instant;

@Entity
@Table(name = "service_metrics")
public class ServiceMetric {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "service_name")
    private String serviceName;

    @Column(name = "cpu_pct")
    private Double cpuPct;

    @Column(name = "ram_pct")
    private Double ramPct;

    @Column(name = "latency_ms")
    private Double latencyMs;

    @Column(name = "error_rate")
    private Double errorRate;

    @Column(name = "is_healthy")
    private Boolean isHealthy;

    @Column(name = "recorded_at")
    private Instant recordedAt;

    @PrePersist
    public void prePersist() {
        this.recordedAt = Instant.now();
    }

    // ── Getters & Setters ──────────────────────────────────────────────────

    public Long getId() { return id; }
    public String getServiceName() { return serviceName; }
    public void setServiceName(String serviceName) { this.serviceName = serviceName; }
    public Double getCpuPct() { return cpuPct; }
    public void setCpuPct(Double cpuPct) { this.cpuPct = cpuPct; }
    public Double getRamPct() { return ramPct; }
    public void setRamPct(Double ramPct) { this.ramPct = ramPct; }
    public Double getLatencyMs() { return latencyMs; }
    public void setLatencyMs(Double latencyMs) { this.latencyMs = latencyMs; }
    public Double getErrorRate() { return errorRate; }
    public void setErrorRate(Double errorRate) { this.errorRate = errorRate; }
    public Boolean getIsHealthy() { return isHealthy; }
    public void setIsHealthy(Boolean isHealthy) { this.isHealthy = isHealthy; }
    public Instant getRecordedAt() { return recordedAt; }
}
