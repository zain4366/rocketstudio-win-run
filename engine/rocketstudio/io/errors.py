"""Error type of the data-only file importers and exporters (QA-02): every malformed file ends
in a MotorFileError with the sidecar error shape, never in another exception."""

from __future__ import annotations


class MotorFileError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def decode(data: bytes | str, what: str, max_bytes: int) -> str:
    """Text of a file given as bytes or str: size limit, UTF-8 (BOM allowed) with Latin-1 as the
    fallback for old files, no NUL bytes."""
    if isinstance(data, str):
        if len(data) > max_bytes:
            raise MotorFileError("FILE_TOO_LARGE", f"the {what} file is larger than {max_bytes // 1000} kB")
        text = data
    else:
        if not isinstance(data, (bytes, bytearray)):
            raise MotorFileError("BAD_FILE", f"the {what} file must be text")
        if len(data) > max_bytes:
            raise MotorFileError("FILE_TOO_LARGE", f"the {what} file is larger than {max_bytes // 1000} kB")
        try:
            text = bytes(data).decode("utf-8-sig")
        except UnicodeDecodeError:
            text = bytes(data).decode("latin-1")
    if "\x00" in text:
        raise MotorFileError("BAD_FILE", f"the {what} file is not text (it holds NUL bytes)",
                             fix="binary files of this type are not supported")
    return text
