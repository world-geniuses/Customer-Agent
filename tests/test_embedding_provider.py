"""Zhipu embedding client tests; no network calls."""
import unittest
from unittest import mock

from config import Config, ConfigModel
from utils.embedding_provider import (
    EmbeddingError,
    ZhipuEmbeddingClient,
    test_embedding_connection as run_embedding_test,
)


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


def _success_payload(dimensions=256, count=1):
    return {
        "model": "embedding-3",
        "data": [
            {"index": index, "embedding": [0.01] * dimensions}
            for index in range(count)
        ],
        "usage": {"prompt_tokens": 8, "total_tokens": 8},
    }


class ZhipuEmbeddingClientTests(unittest.TestCase):
    def test_embed_texts_success_and_request_shape(self):
        response = _FakeResponse(payload=_success_payload(256))
        with mock.patch(
            "utils.embedding_provider.requests.post", return_value=response
        ) as post:
            client = ZhipuEmbeddingClient("key", dimensions=256)
            vectors, usage = client.embed_texts(["退货地址"])

        self.assertEqual(len(vectors), 1)
        self.assertEqual(len(vectors[0]), 256)
        self.assertEqual(usage["total_tokens"], 8)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://open.bigmodel.cn/api/paas/v4/embeddings")
        self.assertEqual(kwargs["json"]["model"], "embedding-3")
        self.assertEqual(kwargs["json"]["dimensions"], 256)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer key")

    def test_test_connection_returns_dimension_and_latency(self):
        response = _FakeResponse(payload=_success_payload(256))
        with mock.patch(
            "utils.embedding_provider.requests.post", return_value=response
        ):
            result = ZhipuEmbeddingClient("key", dimensions=256).test_connection()

        self.assertTrue(result.success)
        self.assertEqual(result.dimension, 256)
        self.assertGreaterEqual(result.latency_ms, 0)

    def test_authentication_error_is_safe(self):
        response = _FakeResponse(status_code=401, payload={})
        with mock.patch(
            "utils.embedding_provider.requests.post", return_value=response
        ):
            result = ZhipuEmbeddingClient("bad-key", dimensions=256).test_connection()

        self.assertFalse(result.success)
        self.assertIn("鉴权", result.message)
        self.assertNotIn("bad-key", result.message)

    def test_dimension_mismatch_is_rejected(self):
        response = _FakeResponse(payload=_success_payload(512))
        with mock.patch(
            "utils.embedding_provider.requests.post", return_value=response
        ):
            result = ZhipuEmbeddingClient("key", dimensions=256).test_connection()

        self.assertFalse(result.success)
        self.assertIn("维度", result.message)

    def test_batch_limit_and_endpoint_rules(self):
        client = ZhipuEmbeddingClient("key", dimensions=256)
        with self.assertRaises(EmbeddingError):
            client.embed_texts(["x"] * 65)
        with self.assertRaises(EmbeddingError):
            ZhipuEmbeddingClient(
                "key",
                api_base="http://open.bigmodel.cn/api/paas/v4",
                dimensions=256,
            ).embed_texts(["x"])

    def test_missing_key_and_unsupported_provider_are_safe(self):
        result = run_embedding_test({
            "provider": "zhipu",
            "api_key": "",
            "dimensions": 1024,
        })
        self.assertFalse(result.success)
        self.assertIn("API Key", result.message)

        result = run_embedding_test({
            "provider": "other",
            "api_key": "key",
            "dimensions": 1024,
        })
        self.assertFalse(result.success)
        self.assertIn("只支持智谱", result.message)

    def test_config_model_has_embedding_defaults_and_secret_round_trip(self):
        model = ConfigModel()
        self.assertEqual(model.embedding.provider, "zhipu")
        self.assertEqual(model.embedding.dimensions, 1024)
        self.assertFalse(model.embedding.enabled)

        data = {
            "llm": {"api_key": "llm-key"},
            "embedding": {"api_key": "embedding-key"},
        }
        restored = Config._restore_secrets(Config._protect_secrets(data))
        self.assertEqual(restored["llm"]["api_key"], "llm-key")
        self.assertEqual(restored["embedding"]["api_key"], "embedding-key")


if __name__ == "__main__":
    unittest.main()
