class RejectedAction(Exception):
    """Expected denial with a safe public message and a fixed audit reason code."""

    def __init__(self, message: str, reason_code: str = "rejected") -> None:
        super().__init__(message)
        self.reason_code = reason_code


class ServiceUnavailable(Exception):
    """An infrastructure failure prevented a trustworthy result."""
