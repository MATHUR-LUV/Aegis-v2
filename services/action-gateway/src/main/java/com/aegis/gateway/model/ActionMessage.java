package com.aegis.gateway.model;

import com.fasterxml.jackson.databind.JsonNode;

public class ActionMessage {
    private String recordId;
    private String incidentId;
    private String toolName;
    private JsonNode toolArgs;

    public String getRecordId()  { return recordId; }
    public void setRecordId(String recordId) { this.recordId = recordId; }

    public String getIncidentId() { return incidentId; }
    public void setIncidentId(String incidentId) { this.incidentId = incidentId; }

    public String getToolName()  { return toolName; }
    public void setToolName(String toolName) { this.toolName = toolName; }

    public JsonNode getToolArgs() { return toolArgs; }
    public void setToolArgs(JsonNode toolArgs) { this.toolArgs = toolArgs; }
}
