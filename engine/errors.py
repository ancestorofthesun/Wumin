"""Engine error hierarchy. Every error carries a stable `code` so a UI can react to it."""


class EngineError(Exception):
    code = "engine_error"

    def __init__(self, message: str, *, hint: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details = details or {}

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        if self.details:
            d["details"] = self.details
        return d


class ConfigError(EngineError):
    code = "config_error"


class HttpError(EngineError):
    code = "http_error"


class ServiceUnavailable(EngineError):
    code = "service_unavailable"


class ForgeError(EngineError):
    code = "forge_error"


class ForgeNotFound(ForgeError):
    code = "forge_not_found"


class ForgeLaunchError(ForgeError):
    code = "forge_launch_failed"


class LMStudioError(EngineError):
    code = "lmstudio_error"


class ModelNotAvailable(LMStudioError):
    code = "llm_model_not_available"


class StructuredOutputError(LMStudioError):
    code = "llm_structured_output_failed"


class DownloadError(EngineError):
    code = "download_error"


class InsufficientDiskSpace(DownloadError):
    code = "insufficient_disk_space"


class ValidationError(EngineError):
    code = "validation_error"


class GenerationError(EngineError):
    code = "generation_error"


class ProviderError(EngineError):
    """Civitai / Hugging Face problems. details.reason is one of: auth_required, auth_failed, gated, not_found,
    rate_limited, unavailable, bad_response."""
    code = "provider_error"


class NotFound(EngineError):
    code = "not_found"


class UserError(ValidationError):
    """A refusal written for people (Stage 4 library, downloads, import): the app shows the message as it is."""
    code = "user_error"
