"""Safe diagnostics. Only local text and recognized REST v2 codes leave the transport."""

from dataclasses import dataclass

import requests

# REST v2 CreativeTonie PATCH errors[].code, errors[].errorCode and transcoding reasons.
_MESSAGES = {
    "invalidChapters": "The Cloud rejected the chapter list.",
    "tooLong": "The playlist exceeds 90 minutes.",
    "tooManyChapters": "The playlist exceeds 250 chapters.",
    "chapterFileTooLong": "A file reference exceeds 1024 characters.",
    "chapterFileTooShort": "A file reference is shorter than 16 characters.",
    "chapterFileInvalid": "A file reference contains invalid characters.",
    "chapterFileNotStr": "A file reference must be a string.",
    "chapterFileMissing": "A chapter has no file reference.",
    "chapterTitleTooLong": "A chapter title exceeds 128 characters.",
    "chapterTitleMissing": "A chapter title is missing.",
    "chapterTitleNotStr": "A chapter title must be a string.",
    "chapterTypeInvalid": "A chapter type is unsupported.",
    "chaptersNotList": "Chapters must be a list.",
    "chapterNotObject": "A chapter must be an object.",
    "chapterIdNotStr": "A chapter ID must be a string.",
    "chapterIdNotUUID": "A chapter ID must be a UUID.",
    "invalidTunesItemFileScheme": "Invalid Tunes item reference.",
    "tunesItemNotFound": "Tunes item not found.",
    "tunesItemNotAllowed": "Tunes item cannot be assigned to this Tonie.",
    "tunesItemNotOwned": "Account does not own this Tunes item.",
    "tunesItemAssignmentInvalid": "Invalid Tunes item assignment.",
    "invalidContentToken": "Invalid content token.",
    "contentTokenNotFound": "Content token not found.",
    "contentTokenNotAllowed": "Content token unavailable for this Tonie.",
    "contentTokenChapterNotFound": "Content token chapter not found.",
    "required": "A required field is missing.",
    "maxLength": "A field exceeds its maximum length.",
    "minLength": "A field is too short.",
    "blank": "A required field is empty.",
    "invalidChoice": "A field has an unsupported value.",
    "invalid": "The Cloud rejected a field value.",
    "wrongFormat": "The Cloud could not process the audio format.",
    "unknownError": "Cloud audio processing failed internally.",
}


@dataclass(frozen=True)
class ErrorInfo:
    operation: str
    http_status: int | None = None
    service_code: str | None = None
    detail: str | None = None

    def __str__(self) -> str:
        parts = [self.operation.replace("_", " ").capitalize()]
        if self.http_status:
            parts.append(f"HTTP {self.http_status}")
        if self.service_code:
            parts.append(self.service_code)
        if self.detail:
            parts.append(self.detail)
        return " · ".join(parts)


def validation_error(operation: str, response: requests.Response) -> ErrorInfo:
    status = response.status_code
    if status == 400 and len(response.content) <= 65536:
        try:
            body = response.json()
        except (ValueError, RecursionError):
            body = None
        errors = body.get("errors") if isinstance(body, dict) else None
        if isinstance(errors, list):
            for item in errors:
                if isinstance(item, dict):
                    for code in (item.get("errorCode"), item.get("code")):
                        if isinstance(code, str) and code in _MESSAGES:
                            return ErrorInfo(operation, status, code, _MESSAGES[code])
    return ErrorInfo(operation, status)


def transcoding_error(operation: str, reasons: tuple[str, ...]) -> ErrorInfo:
    code = next((r for r in reasons if r in ("tooLong", "wrongFormat", "unknownError")), None)
    return ErrorInfo(operation, service_code=code, detail=_MESSAGES.get(code) if code else None)


def network_error(operation: str, exc: requests.RequestException) -> ErrorInfo:
    if isinstance(exc, requests.exceptions.SSLError):
        detail = "TLS negotiation failed."
    elif isinstance(exc, requests.Timeout):
        detail = "Request timed out."
    else:
        detail = "Connection failed."
    return ErrorInfo(operation, exc.response.status_code if exc.response is not None else None, detail=detail)
