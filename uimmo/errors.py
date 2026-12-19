"""Errors the user can do something about.

The message of a ``ValidationError`` is a German sentence written for the person at the
screen. Pages show it as it is; everything else that goes wrong is logged and answered with
a fixed sentence, never with the text of the exception.
"""


class ValidationError(ValueError):
    def __init__(self, message: str, field: str = ''):
        super().__init__(message)
        self.message = message
        self.field = field


class NotFound(LookupError):
    """The record a request names does not exist (any more)."""
