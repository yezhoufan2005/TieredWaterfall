"""OpenAI 兼容的对话接口客户端，只负责传输、重试和用量记录

密钥来源为本机环境变量、.env 或页面保存的本机库配置；不写入日志或错误信息
"""

import json
import os
import time
from dataclasses import dataclass
from http.client import HTTPException as HttpException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class ModelError(Exception):
    """调用失败。message 面向用户，不含密钥和请求内容"""


class ServiceError(ModelError):
    """服务不可用、鉴权失败或重试后仍限流，与具体字段无关，批次应停止而不是逐行失败"""


@dataclass(frozen=True)
class Reply:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    cached_prompt_tokens: int = 0


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    api_key: str
    model: str
    # 默认直连。urllib 会自动使用 macOS 系统代理，本机代理改写证书时请求失败
    proxy: str = ""

    @property
    def host(self) -> str:
        return self.base_url.split("://", 1)[-1].split("/", 1)[0]


def load_config(env_file: Path = Path(".env"), prefix: str = "TW_MODEL") -> ModelConfig | None:
    """环境变量优先，其次读取仓库根目录 .env，缺任一项时视为未配置"""
    values = {}
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                values[key.strip()] = value.strip()
    names = (
        f"{prefix}_BASE_URL",
        f"{prefix}_API_KEY",
        f"{prefix}_NAME",
        f"{prefix}_PROXY",
    )
    pick = {name: os.environ.get(name) or values.get(name, "") for name in names}
    if not all(pick[name] for name in names[:3]):
        return None
    return ModelConfig(
        base_url=pick[names[0]].rstrip("/"),
        api_key=pick[names[1]],
        model=pick[names[2]],
        proxy=pick[names[3]],
    )


def load_vision_config(env_file: Path = Path(".env")) -> ModelConfig | None:
    """可选本地视觉模型配置，未完整配置时不启用视觉调用"""
    return load_config(env_file, prefix="TW_VISION")


class ChatClient:
    # 限流和服务端错误可重试，鉴权或请求格式错误立即失败
    RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

    def __init__(self, config: ModelConfig, timeout: float = 90, retries: int = 2):
        self.config = config
        self.timeout = timeout
        self.retries = retries
        proxies = {"http": config.proxy, "https": config.proxy} if config.proxy else {}
        self.opener = build_opener(ProxyHandler(proxies))

    # 推理模型的思考过程也计入 max_tokens，上限过低时正文会被截断
    def complete(
        self,
        system: str,
        user: str,
        max_tokens: int = 16000,
        thinking_disabled: bool = False,
    ) -> Reply:
        payload = {
            "model": self.config.model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if thinking_disabled:
            payload["thinking"] = {"type": "disabled"}
        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode()
        request = Request(
            f"{self.config.base_url}/v1/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
        )
        for attempt in range(self.retries + 1):
            started = time.monotonic()
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    data = json.load(response)
                break
            except HTTPError as error:
                code = error.code
                error.close()
                if code in (401, 403):
                    raise ServiceError(f"模型服务拒绝访问（HTTP {code}），请检查密钥") from None
                if code not in self.RETRY_STATUS:
                    raise ModelError(f"模型服务返回 HTTP {code}") from None
                if attempt == self.retries:
                    raise ServiceError(f"模型服务暂不可用（HTTP {code}）") from None
            except (URLError, TimeoutError, OSError, HttpException, UnicodeDecodeError) as error:
                if attempt == self.retries:
                    reason = "超时" if isinstance(error, TimeoutError) else "网络不可用"
                    if "CERTIFICATE_VERIFY_FAILED" in str(error):
                        reason = "证书校验失败，请检查网络代理"
                    raise ServiceError(f"模型服务{reason}") from None
            except json.JSONDecodeError:
                raise ModelError("模型服务返回的不是 JSON") from None
            time.sleep(2**attempt)
        try:
            choice = data["choices"][0]
            usage = data.get("usage") or {}
            if choice.get("finish_reason") == "length":
                raise ModelError("模型输出超过长度上限")
            return Reply(
                content=choice["message"]["content"] or "",
                model=data.get("model") or self.config.model,
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                latency_ms=round((time.monotonic() - started) * 1000),
                cached_prompt_tokens=int(
                    (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                ),
            )
        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelError("模型服务响应缺少必要字段") from None
