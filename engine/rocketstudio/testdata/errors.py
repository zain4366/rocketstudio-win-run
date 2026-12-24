"""Error type of the Test Data module (TST-01..07; QA-02): every malformed record, mapping or fit ends in a TestDataError with the
sidecar error shape {code, message, why, fix, field}, never in another exception."""

from __future__ import annotations


class TestDataError(ValueError):
    __test__ = False                                   # not a pytest test class

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}
