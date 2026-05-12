package com.aegis.gateway.config;

import com.aegis.gateway.service.MCPToolService;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

/**
 * Direct REST endpoint so the Brain can call tools without
 * going through the Kafka round-trip (which was causing timeouts).
 */
@RestController
@RequestMapping("/execute")
public class ExecuteController {

    private final MCPToolService toolService;
    private final ObjectMapper mapper = new ObjectMapper();

    public ExecuteController(MCPToolService toolService) {
        this.toolService = toolService;
    }

    @PostMapping
    public Map<String, Object> execute(@RequestBody Map<String, Object> body) {
        String toolName = (String) body.getOrDefault("toolName", "");
        Object argsObj  = body.get("toolArgs");

        JsonNode argsNode;
        try {
            argsNode = mapper.valueToTree(argsObj);
        } catch (Exception e) {
            argsNode = mapper.createObjectNode();
        }

        System.out.printf("[Gateway-REST] Executing: %s(%s)%n",
                toolName, argsNode.toString().substring(0, Math.min(80, argsNode.toString().length())));

        Map<String, Object> result = toolService.executeTool(toolName, argsNode);

        System.out.printf("[Gateway-REST] Done: %s → success=%s%n",
                toolName, !result.containsKey("error"));

        return result;
    }

    @GetMapping("/health")
    public Map<String, String> health() {
        return Map.of("status", "ok", "service", "aegis-action-gateway");
    }
}
