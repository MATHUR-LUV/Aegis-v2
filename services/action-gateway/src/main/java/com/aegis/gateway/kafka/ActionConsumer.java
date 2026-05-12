package com.aegis.gateway.kafka;

import com.aegis.gateway.model.ActionMessage;
import com.aegis.gateway.model.ResultMessage;
import com.aegis.gateway.service.MCPToolService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

import java.util.Map;

@Component
public class ActionConsumer {

    private final MCPToolService toolService;
    private final KafkaTemplate<String, String> kafkaTemplate;
    private final ObjectMapper objectMapper = new ObjectMapper();

    public ActionConsumer(MCPToolService toolService,
                          KafkaTemplate<String, String> kafkaTemplate) {
        this.toolService   = toolService;
        this.kafkaTemplate = kafkaTemplate;
    }

    @KafkaListener(topics = "actions.pending", groupId = "action-gateway-consumer")
    public void onAction(String rawMessage) {
        System.out.println("[Gateway] ← Received action: " + rawMessage.substring(0, Math.min(120, rawMessage.length())));

        ActionMessage msg;
        try {
            msg = objectMapper.readValue(rawMessage, ActionMessage.class);
        } catch (Exception e) {
            System.err.println("[Gateway] Failed to parse action message: " + e.getMessage());
            return;
        }

        // Execute the tool
        Map<String, Object> toolResult = toolService.executeTool(msg.getToolName(), msg.getToolArgs());

        boolean success = !toolResult.containsKey("error");
        ResultMessage result = new ResultMessage(
            msg.getRecordId(),
            msg.getIncidentId(),
            msg.getToolName(),
            success,
            toolResult
        );

        // Send result back to Brain
        try {
            String resultJson = objectMapper.writeValueAsString(result);
            kafkaTemplate.send("actions.results", msg.getIncidentId(), resultJson);
            System.out.printf("[Gateway] → Sent result for %s: success=%s%n",
                msg.getToolName(), success);
        } catch (Exception e) {
            System.err.println("[Gateway] Failed to send result: " + e.getMessage());
        }
    }
}
