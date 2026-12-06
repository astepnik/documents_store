"""Error classes every adapter maps its failures to (XC-05)."""


class TransientError(Exception):
    """Worth retrying: timeouts, throttling, connection drops."""


class PermanentError(Exception):
    """Retrying will not help. `reason` is a short machine-readable code."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
