class PipelineError(Exception):
    pass


class ProcessMachineOccupiedError(Exception):
    pass


class UserInputNotRequestedError(RuntimeError):
    """A job command like next/reject/abort arrived, but no job is waiting for it."""

    pass


class WrongMediaTypeError(Exception):
    """Used for example if videos are send to printer (which does not work even in 2025 ;)"""

    pass


class ShareParameterError(ValueError):
    pass


class ShareCommandError(RuntimeError):
    pass


class BackendNotRunning(Exception):
    pass


class PaymentRequiredError(Exception):
    """The booth is locked or the paid session does not include this. The message can be shown to guests."""
