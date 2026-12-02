class ApplicationError(Exception):
    """Expected use-case failure safe to translate at an adapter boundary."""

    @property
    def code(self) -> str:
        """The short code callers compare against, e.g. "DAILY_SENDING_LIMIT_REACHED"."""
        return str(self.args[0]) if self.args else type(self).__name__


class NotFoundError(ApplicationError):
    pass


class ConflictError(ApplicationError):
    pass


class AuthorizationError(ApplicationError):
    pass
