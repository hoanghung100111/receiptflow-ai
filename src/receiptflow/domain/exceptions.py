"""Domain exception hierarchy rooted at ReceiptFlowError."""


class ReceiptFlowError(Exception):
    """Root application error carrying a stable machine-readable code."""

    def __init__(self, message: str, error_code: str = "RECEIPTFLOW_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


class ValidationDomainError(ReceiptFlowError):
    """Raised when user input or image metadata violates domain rules."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="VALIDATION_ERROR")


class InvalidStateTransitionError(ReceiptFlowError):
    """Raised when an operation violates ExpenseCase state machine invariants."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="INVALID_STATE_TRANSITION")


class AuthorizationError(ReceiptFlowError):
    """Raised when an actor lacks role or ownership permission."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="FORBIDDEN")


class AuthenticationError(ReceiptFlowError):
    """Raised when credentials or webhook signatures fail verification."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="UNAUTHORIZED")


class ResourceNotFoundError(ReceiptFlowError):
    """Raised when a requested ExpenseCase or SubmissionVersion does not exist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="NOT_FOUND")


class ConflictDomainError(ReceiptFlowError):
    """Raised on optimistic concurrency or duplicate decision conflicts."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="CONFLICT")


class RateLimitExceededError(ReceiptFlowError):
    """Raised when caller traffic exceeds configured sliding-window quota."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="RATE_LIMITED")


class ExternalDependencyError(ReceiptFlowError):
    """Raised when Cloud OCR, VLM, LLM, or n8n endpoints fail."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message, error_code="EXTERNAL_DEPENDENCY_ERROR")
        self.retryable = retryable


class DatasetPolicyViolationError(ReceiptFlowError):
    """Raised when sending restricted dataset samples to external Cloud APIs."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="DATASET_POLICY_VIOLATION")


class DataOpsAuditError(ReceiptFlowError):
    """Raised when dataset manifests violate integrity or split-leakage bounds."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="DATAOPS_AUDIT_FAILED")


class MlOpsGateError(ReceiptFlowError):
    """Raised when candidate extraction metrics fail MLOps promotion gates."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="MLOPS_GATE_BLOCKED")
