"""OpenAI-compatible HTTP adapter, including actual incremental completion streaming."""

import json
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from relyassist.config import Settings


class ProviderError(RuntimeError):
    def __init__(self, message: str, usage: dict | None = None):
        super().__init__(message)
        self.usage = usage or {}


class ChatProvider:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(timeout=settings.request_timeout)

    async def close(self):
        await self.client.aclose()

    async def complete(
        self,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        on_token: Callable[[str], Awaitable[None]] | None = None,
    ) -> dict:
        if not self.settings.api_key:
            raise ProviderError("API_KEY_MISSING: 请在本机 .env 配置 RELYASSIST_API_KEY")
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": min(1000, self.settings.max_output_tokens)
            if tools
            else self.settings.max_output_tokens,
            "stream": on_token is not None,
        }
        if urlparse(self.settings.base_url).hostname == "api.deepseek.com":
            payload["thinking"] = {
                "type": "enabled" if self.settings.deepseek_thinking else "disabled"
            }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if on_token:
            payload["stream_options"] = {"include_usage": True}
        endpoint = self.settings.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.settings.api_key}"}
        try:
            if not on_token:
                response = await self.client.post(endpoint, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
                reason = data["choices"][0].get("finish_reason")
                if reason not in (None, "stop", "tool_calls"):
                    raise ProviderError(
                        "MODEL_OUTPUT_INCOMPLETE: 模型未正常完成工具阶段", data.get("usage")
                    )
                return {"message": data["choices"][0]["message"], "usage": data.get("usage", {})}
            content, usage, finished = [], {}, False
            async with self.client.stream(
                "POST", endpoint, headers=headers, json=payload
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        finished = True
                        break
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise ProviderError("MODEL_STREAM_INVALID: 无法解析模型流式事件") from exc
                    if data.get("error"):
                        raise ProviderError("MODEL_STREAM_ERROR: 上游模型报告流式错误")
                    if data.get("usage"):
                        usage = data["usage"]
                    choices = data.get("choices", [])
                    if choices:
                        delta = choices[0].get("delta", {}).get("content")
                        if delta:
                            content.append(delta)
                            await on_token(delta)
                        reason = choices[0].get("finish_reason")
                        if reason == "length":
                            raise ProviderError("MODEL_OUTPUT_TRUNCATED: 模型输出达到上限", usage)
                        if reason not in (None, "stop"):
                            raise ProviderError("MODEL_OUTPUT_INCOMPLETE: 模型输出被中止", usage)
                        if reason == "stop":
                            finished = True
            if not finished:
                raise ProviderError("MODEL_STREAM_INTERRUPTED: 上游流未正常结束")
            return {"message": {"role": "assistant", "content": "".join(content)}, "usage": usage}
        except httpx.HTTPStatusError as exc:
            # Do not echo remote bodies, headers or credentials into traces.
            raise ProviderError(f"MODEL_HTTP_{exc.response.status_code}: 模型请求未成功") from exc
        except httpx.TimeoutException as exc:
            raise ProviderError("MODEL_TIMEOUT: 模型请求超时") from exc
        except httpx.RequestError as exc:
            raise ProviderError("MODEL_CONNECTION_ERROR: 模型连接失败") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("MODEL_RESPONSE_INVALID: 模型返回结构不完整") from exc
