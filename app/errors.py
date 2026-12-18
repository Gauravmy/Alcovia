"""The four error codes the API is allowed to return, and the exception that carries them."""

FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
INVALID_REQUEST = "invalid_request"
NEEDS_CLARIFICATION = "needs_clarification"

ERROR_CODES = (FORBIDDEN, NOT_FOUND, INVALID_REQUEST, NEEDS_CLARIFICATION)


class ToolError(Exception):
    """Raised anywhere in tool handling; the server turns it into an error envelope."""

    def __init__(self, code: str, message: str):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message

    def to_envelope(self) -> dict:
        return {"ok": False, "error": {"code": self.code, "message": self.message}}
