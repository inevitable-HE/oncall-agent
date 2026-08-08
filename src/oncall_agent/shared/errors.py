"""统一错误体系：基类 + 领域错误（G8：envelope {error:{code,message,trace_id}}）。

按执行约束：只做基类与 M1 需要的具体错误，不建过度框架。
"""

from __future__ import annotations


class OnCallError(Exception):
    """统一异常基类：由全局 Exception Handler 转为错误 envelope。"""

    code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(
        self, message: str, *, code: str | None = None, http_status: int | None = None
    ) -> None:
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.message = message
        super().__init__(message)


class DocumentUnsupportedError(OnCallError):
    code = "DOCUMENT_UNSUPPORTED"
    http_status = 415


class DocumentTooLargeError(OnCallError):
    code = "DOCUMENT_TOO_LARGE"
    http_status = 413


class DocumentParseError(OnCallError):
    code = "DOCUMENT_PARSE_FAILED"
    http_status = 422


class DocumentNotFoundError(OnCallError):
    code = "DOCUMENT_NOT_FOUND"
    http_status = 404


class VectorStoreUnavailableError(OnCallError):
    code = "VECTORSTORE_UNAVAILABLE"
    http_status = 503


class EmbeddingFailedError(OnCallError):
    code = "EMBEDDING_FAILED"
    http_status = 502


class RetrievalFailedError(OnCallError):
    code = "RETRIEVAL_FAILED"
    http_status = 502


class ModelUnavailableError(OnCallError):
    code = "MODEL_UNAVAILABLE"
    http_status = 503
