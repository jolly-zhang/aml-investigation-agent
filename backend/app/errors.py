from __future__ import annotations

# 第 7 章错误矩阵。fatal 均为 true。recoverable 与预警状态在此固定。

ERROR_SPEC = {
    "LLM_TIMEOUT": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "模型调用超时",
    },
    "LLM_ERROR": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "模型调用失败",
    },
    "LLM_NO_TOOL_CALL": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "模型连续未调用工具，调查失败",
    },
    "MAX_STEPS_EXCEEDED": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "未完成",
        "investigation_status": "incomplete",
        "message": "已达最大步数 {max_steps}，调查未完成",
    },
    "INVALID_CONCLUSION": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "结论校验失败",
    },
    "DB_ERROR": {
        "fatal": True,
        "recoverable": False,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "数据库不可用",
    },
    "ABORTED": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "aborted",
        "message": "调查已取消",
    },
    "TOOL_ERROR": {
        "fatal": True,
        "recoverable": True,
        "alert_status": "失败",
        "investigation_status": "failed",
        "message": "同一工具连续失败，调查终止",
    },
}
