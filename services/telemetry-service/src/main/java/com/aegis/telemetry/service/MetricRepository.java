package com.aegis.telemetry.service;

import com.aegis.telemetry.model.ServiceMetric;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.stereotype.Repository;

import java.util.List;

@Repository
public interface MetricRepository extends JpaRepository<ServiceMetric, Long> {

    @Query(value = "SELECT * FROM service_metrics WHERE service_name = ?1 " +
                   "ORDER BY recorded_at DESC LIMIT ?2",
           nativeQuery = true)
    List<ServiceMetric> findRecentByService(String serviceName, int limit);
}
