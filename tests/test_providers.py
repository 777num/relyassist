import json

import httpx
import pytest

from relyassist.config import Settings
from relyassist.providers import ChatProvider, ProviderError


@pytest.mark.asyncio
async def test_real_stream_protocol_reassembles_chunks_and_usage(tmp_path):
    async def handler(request):
        assert request.headers["Authorization"] == "Bearer local-test"
        assert json.loads(request.content)["stream"] is True
        content = (
            "".join(
                "data: " + json.dumps(item) + "\n\n"
                for item in [
                    {"choices": [{"delta": {"content": "证据"}}]},
                    {"choices": [{"delta": {"content": " [S1]"}, "finish_reason": "stop"}]},
                    {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3}},
                ]
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=content)

    provider = ChatProvider(Settings(api_key="local-test", data_dir=tmp_path, _env_file=None))
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tokens = []

    async def token(text):
        tokens.append(text)

    try:
        result = await provider.complete([{"role": "user", "content": "test"}], on_token=token)
        assert "".join(tokens) == result["message"]["content"] == "证据 [S1]"
        assert result["usage"]["prompt_tokens"] == 10
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_upstream_failure_does_not_echo_secret(tmp_path):
    provider = ChatProvider(Settings(api_key="secret-key", data_dir=tmp_path, _env_file=None))
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(401, text="secret-key"))
    )
    try:
        with pytest.raises(ProviderError) as error:
            await provider.complete([])
        assert "secret-key" not in str(error.value)
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_deepseek_non_thinking_and_truncated_stream_preserves_known_usage(tmp_path):
    async def handler(request):
        payload = json.loads(request.content)
        assert payload["thinking"] == {"type": "disabled"}
        return httpx.Response(
            200,
            text="data: "
            + json.dumps(
                {
                    "choices": [{"delta": {"content": "partial"}, "finish_reason": "length"}],
                    "usage": {"total_tokens": 123},
                }
            )
            + "\n\n",
        )

    provider = ChatProvider(Settings(api_key="fixture", data_dir=tmp_path, _env_file=None))
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def token(text):
        pass

    try:
        with pytest.raises(ProviderError) as error:
            await provider.complete([], on_token=token)
        assert error.value.usage["total_tokens"] == 123
    finally:
        await provider.close()
