"""EMP portal API error helper.

Every failure leaves the backend in the project envelope the React pages read:
``{"errors": {"message": "..."}}`` or field-keyed ``{"errors": {"newOtp": "..."}}``.
Raising :class:`EmpError` from anywhere in the call stack lets DRF's exception
handler wrap it, so views stay about the happy path.
"""

from rest_framework import exceptions


class EmpError(exceptions.APIException):
    """A handled portal failure: ``status`` plus a message or field-keyed errors."""

    status_code = 400
    default_detail = {"message": "Request failed."}
    default_code = "emp_error"

    def __init__(self, message=None, status=None, errors=None):
        super().__init__(
            detail=errors if errors else {"message": message or "Request failed."}
        )
        if status is not None:
            self.status_code = status
