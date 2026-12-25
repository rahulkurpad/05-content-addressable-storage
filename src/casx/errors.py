class CasError(Exception):
    pass


class InvalidInput(CasError):
    pass


class IntegrityError(CasError):
    pass


class ManifestError(CasError):
    pass


class AuthorizationError(CasError):
    pass


class InjectedCrash(BaseException):
    """Raised by fault-injection hooks; BaseException so ingest code cannot swallow it."""
