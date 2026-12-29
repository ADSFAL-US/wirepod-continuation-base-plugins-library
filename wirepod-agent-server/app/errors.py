from __future__ import annotations


class AgentError(Exception):
    def __init__(self, status_code: int, message: str, error_type: str = "agent_error") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.error_type = error_type
