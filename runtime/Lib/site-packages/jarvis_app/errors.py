"""Structured errors. `message` is always safe to show to the user; `code` is for diagnosis."""


class JarvisError(Exception):
    code = "OPERATION_FAILED"
    status = 400

    def __init__(self, message: str, code: str | None = None, **details):
        super().__init__(message)
        self.message = message
        self.code = code or type(self).code
        self.details = details


class Denied(JarvisError):
    code = "POLICY_DENIED"
    status = 403


class Declined(JarvisError):
    """The user said no, or didn't answer."""

    code = "APPROVAL_DECLINED"
    status = 403


class NotFound(JarvisError):
    code = "NOT_FOUND"
    status = 404


class Unavailable(JarvisError):
    code = "UNAVAILABLE"
    status = 503


class Busy(JarvisError):
    code = "WORKER_BUSY"
    status = 503


class TimedOut(JarvisError):
    code = "OPERATION_TIMEOUT"
    status = 504


class Cancelled(JarvisError):
    code = "OPERATION_CANCELLED"


class PinNeeded(Denied):
    """A privileged change arrived without a PIN. The window asks, then sends it again."""

    code = "AUTH_PIN_REQUIRED"

    def __init__(self, action: str, shown: list[tuple[str, str]]):
        super().__init__("Your PIN is needed for this.", needs_pin=True, action=action, shown=[{"label": k, "value": v} for k, v in shown])


class NeedsClarification(JarvisError):
    """The request is understood but something is missing.

    `choices` is a list of {label, detail, intent, params}. `fill` names the
    parameter that a free-text answer supplies. The answer goes back to the
    same step of the same task and is validated from scratch.
    """

    code = "NEEDS_CLARIFICATION"

    def __init__(self, message: str, choices: list[dict] | None = None, fill: str = ""):
        super().__init__(message)
        self.choices, self.fill = choices or [], fill
