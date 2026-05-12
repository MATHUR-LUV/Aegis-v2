package com.aegis.gateway.model;

import java.util.Map;

public class ResultMessage {
    private String recordId;
    private String incidentId;
    private String toolName;
    private boolean success;
    private Object result;

    public ResultMessage() {}

    public ResultMessage(String recordId, String incidentId,
                         String toolName, boolean success, Object result) {
        this.recordId   = recordId;
        this.incidentId = incidentId;
        this.toolName   = toolName;
        this.success    = success;
        this.result     = result;
    }

    public String getRecordId()   { return recordId; }
    public String getIncidentId() { return incidentId; }
    public String getToolName()   { return toolName; }
    public boolean isSuccess()    { return success; }
    public Object getResult()     { return result; }

    public void setRecordId(String v)   { this.recordId = v; }
    public void setIncidentId(String v) { this.incidentId = v; }
    public void setToolName(String v)   { this.toolName = v; }
    public void setSuccess(boolean v)   { this.success = v; }
    public void setResult(Object v)     { this.result = v; }
}
