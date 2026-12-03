"""Embedding provider clients and configuration helpers.

Embeddings are a separate provider from the chat LLM: a user may use DeepSeek
for chat and Zhipu for vectors, or vice versa.  The first supported provider is
Zhipu Embedding-3, using its OpenAI-compatible embedding endpoint directly.
"""
from __future__ import annotations

import ipaddress
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Tuple
from urllib.parse import urlsplit

import requests

from utils.logger_loguru import get_logger

logger = get_logger("EmbeddingProvider")

ZHIPU_PROVIDER = "zhipu"
ZHIPU_DEFAULT_API_BASE = "https://open.bigmodel.cn/api/paas/v4"
ZHIPU_DEFAULT_MODEL = "embedding-3"
DEFAULT_DIMENSIONS = 1024
SUPPORTED_DIMENSIONS = (256, 512, 1024, 2048)
MAX_BATCH_SIZE = 64
MAX_INPUT_TOKENS = 3072
REQUEST_TIMEOUT_SECONDS = 20.0


class EmbeddingError(RuntimeError):
    """Safe embedding failure; never contains the API key."""

    def __init__(self, category: str, safe_message: str):
        super().__init__(safe_message)
        self.category = category
        self.safe_message = safe_message


@dataclass(frozen=True)
class EmbeddingTestResult:
    success: bool
    message: str
    dimension: int = 0
    latency_ms: float = 0.0
    usage: Dict[str, Any] = field(default_factory=dict)


def _validate_api_base(api_base: str) -> str:
    """Accept only a plain HTTPS endpoint; reject local/private targets."""
    base = str(api_base or "").strip().rstrip("/")
    if not base:
        base = ZHIPU_DEFAULT_API_BASE
    try:
        parsed = urlsplit(base)
    except ValueError as exc:
        raise EmbeddingError("invalid_endpoint", "向量接口地址格式不正确") from exc

    if parsed.scheme.lower() != "https":
        raise EmbeddingError("invalid_endpoint", "向量接口必须使用 HTTPS")
    if parsed.username or parsed.password:
        raise EmbeddingError("invalid_endpoint", "向量接口地址不能包含账号密码")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise EmbeddingError("invalid_endpoint", "向量接口地址缺少主机名")
    if host in {"localhost", "metadata.google.internal"} or host.endswith(
        (".local", ".localhost", ".internal")
    ):
        raise EmbeddingError("invalid_endpoint", "向量接口不能指向本机或内网")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return base
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
        or not address.is_global
    ):
        raise EmbeddingError("invalid_endpoint", "向量接口不能指向本机或内网")
    return base


def _endpoint_url(api_base: str) -> str:
    base = _validate_api_base(api_base)
    return base if base.lower().endswith("/embeddings") else f"{base}/embeddings"


def _normalize_texts(texts: Iterable[str]) -> List[str]:
    values = [str(text or "").strip() for text in texts]
    if not values or any(not value for value in values):
        raise EmbeddingError("invalid_input", "向量化文本不能为空")
    if len(values) > MAX_BATCH_SIZE:
        raise EmbeddingError(
            "invalid_input", f"单次最多向量化 {MAX_BATCH_SIZE} 条文本"
        )
    return values


class ZhipuEmbeddingClient:
    """Minimal Zhipu Embedding-3 client.

    The endpoint accepts at most 64 inputs and 3072 tokens per input.  Callers
    are responsible for chunking long knowledge text before calling this class.
    """

    def __init__(
        self,
        api_key: str,
        *,
        api_base: str = ZHIPU_DEFAULT_API_BASE,
        model_name: str = ZHIPU_DEFAULT_MODEL,
        dimensions: int = DEFAULT_DIMENSIONS,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ):
        self.api_key = str(api_key or "").strip()
        self.api_base = api_base
        self.model_name = str(model_name or ZHIPU_DEFAULT_MODEL).strip()
        self.dimensions = int(dimensions)
        self.timeout = float(timeout)
        if not self.api_key:
            raise EmbeddingError("missing_api_key", "请先填写向量模型 API Key")
        if not 256 <= self.dimensions <= 2048:
            raise EmbeddingError("invalid_dimensions", "向量维度必须在 256-2048 之间")

    def _build_payload(self, texts: List[str]) -> Dict[str, Any]:
        return {
            "model": self.model_name,
            "input": texts,
            "dimensions": self.dimensions,
        }

    def embed_texts(self, texts: Iterable[str]) -> Tuple[List[List[float]], Dict[str, Any]]:
        """Embed one batch and return (vectors, usage)."""
        values = _normalize_texts(texts)
        url = _endpoint_url(self.api_base)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        started = time.perf_counter()
        try:
            response = requests.post(
                url,
                headers=headers,
                json=self._build_payload(values),
                timeout=self.timeout,
            )
        except requests.Timeout as exc:
            raise EmbeddingError("timeout", "向量接口请求超时") from exc
        except requests.RequestException as exc:
            raise EmbeddingError("network", "无法连接向量接口") from exc

        if response.status_code == 401 or response.status_code == 403:
            raise EmbeddingError("authentication", "向量模型鉴权失败，请检查 API Key")
        if response.status_code == 429:
            raise EmbeddingError("rate_limit", "向量接口请求过于频繁，请稍后重试")
        if response.status_code >= 400:
            raise EmbeddingError(
                "provider", f"向量接口返回错误（HTTP {response.status_code}）"
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise EmbeddingError("invalid_response", "向量接口返回的不是 JSON") from exc
        if not isinstance(body, dict):
            raise EmbeddingError("invalid_response", "向量接口返回结构异常")

        rows = body.get("data")
        if not isinstance(rows, list) or len(rows) != len(values):
            raise EmbeddingError("invalid_response", "向量接口返回条数与请求不一致")

        ordered: List[Tuple[int, List[float]]] = []
        for row in rows:
            if not isinstance(row, dict):
                raise EmbeddingError("invalid_response", "向量接口返回结构异常")
            try:
                index = int(row.get("index", len(ordered)))
                vector = row.get("embedding")
                if not isinstance(vector, list) or not vector:
                    raise ValueError("missing embedding")
                vector = [float(value) for value in vector]
            except (TypeError, ValueError) as exc:
                raise EmbeddingError("invalid_response", "向量接口返回向量格式异常") from exc
            if len(vector) != self.dimensions:
                raise EmbeddingError(
                    "invalid_response",
                    f"供应商返回维度 {len(vector)} 与配置 {self.dimensions} 不一致",
                )
            ordered.append((index, vector))

        ordered.sort(key=lambda item: item[0])
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        logger.info(
            "embedding batch ok: "
            f"model={self.model_name} count={len(values)} "
            f"dimensions={self.dimensions} latency_ms="
            f"{(time.perf_counter() - started) * 1000:.1f}"
        )
        return [vector for _, vector in ordered], usage

    def test_connection(self) -> EmbeddingTestResult:
        """Run a tiny request so the settings page can validate the profile."""
        started = time.perf_counter()
        try:
            vectors, usage = self.embed_texts(["这是一条向量模型连接测试文本。"])
            latency_ms = (time.perf_counter() - started) * 1000
            dimension = len(vectors[0]) if vectors else 0
            return EmbeddingTestResult(
                success=True,
                message=f"连接成功，返回 {dimension} 维向量",
                dimension=dimension,
                latency_ms=latency_ms,
                usage=usage,
            )
        except EmbeddingError as exc:
            return EmbeddingTestResult(
                success=False,
                message=exc.safe_message,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:
            logger.error(
                "embedding test failed: "
                f"error_type={type(exc).__name__}"
            )
            return EmbeddingTestResult(
                success=False,
                message="连接测试失败，请检查配置",
                latency_ms=(time.perf_counter() - started) * 1000,
            )


def create_embedding_client(config: Dict[str, Any]) -> ZhipuEmbeddingClient:
    """Build the configured provider client; only Zhipu is supported for now."""
    provider = str(config.get("provider") or ZHIPU_PROVIDER).strip().lower()
    if provider != ZHIPU_PROVIDER:
        raise EmbeddingError("unsupported_provider", "暂只支持智谱向量模型")
    return ZhipuEmbeddingClient(
        config.get("api_key", ""),
        api_base=str(config.get("api_base") or ZHIPU_DEFAULT_API_BASE),
        model_name=str(config.get("model_name") or ZHIPU_DEFAULT_MODEL),
        dimensions=int(config.get("dimensions") or DEFAULT_DIMENSIONS),
    )


def test_embedding_connection(config: Dict[str, Any]) -> EmbeddingTestResult:
    """Settings-page entry point: validate and test without raising."""
    try:
        return create_embedding_client(config).test_connection()
    except EmbeddingError as exc:
        return EmbeddingTestResult(success=False, message=exc.safe_message)
    except Exception as exc:
        logger.error(
            "embedding profile test failed: "
            f"error_type={type(exc).__name__}"
        )
        return EmbeddingTestResult(success=False, message="连接测试失败，请检查配置")


__all__ = [
    "DEFAULT_DIMENSIONS",
    "EmbeddingError",
    "EmbeddingTestResult",
    "SUPPORTED_DIMENSIONS",
    "ZHIPU_DEFAULT_API_BASE",
    "ZHIPU_DEFAULT_MODEL",
    "ZHIPU_PROVIDER",
    "ZhipuEmbeddingClient",
    "create_embedding_client",
    "test_embedding_connection",
]
