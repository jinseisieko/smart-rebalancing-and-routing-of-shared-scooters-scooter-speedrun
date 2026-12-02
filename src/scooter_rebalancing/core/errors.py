"""Domain-specific errors shared by all modules."""


class ScooterError(Exception):
    """Base class for expected application errors."""


class InvalidInputError(ScooterError):
    """Raised when an input scenario violates the input contract."""


class NoPathError(ScooterError):
    """Raised when no path connects two places."""


class InvalidPlanError(ScooterError):
    """Raised when a plan violates execution constraints."""


class SolverTimeout(ScooterError):
    """Raised only when no feasible fallback plan can be returned."""
