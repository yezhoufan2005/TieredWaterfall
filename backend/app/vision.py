"""可选的本地视觉模型适配：只描述图片可见内容并作为待核对证据

模型不直接定级，也不参与规则推导；严格外发模式完全跳过视觉模型。
发送的图片只在本机到配置的视觉模型之间传输，不保存原图，不在调用记录中保存图片内容
"""

import base64
import json
import time
from http.client import HTTPException as HttpException
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .documents import VisionEngine, VisionPage
from .llm import ModelConfig, ModelError, ServiceError, load_vision_config

if TYPE_CHECKING:
    from .store import Store

VISION_SYSTEM = (
    "你是水利报告图像辅助识别器。请描述图片中可见的图表标题、图例、坐标轴、区域标签、"
    "数值、图片来源和图片说明，并说明不确定之处。不要猜测图片中看不到的信息，不要给出分类分级级别，"
    "不要输出任何未出现在图片中的结论。只输出 JSON："
    '{"text": "可见内容描述", "issues": ["需要人工核对的问题"]}'
)
MAX_HINT_CHARS = 600


def _mime(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    return "image/png"


class VisionClient:
    """OpenAI 兼容的本地视觉模型客户端，仅发送单张图片"""

    RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

    def __init__(self, config: ModelConfig, timeout: float = 120, retries: int = 2):
        self.config = config
        self.timeout = timeout
        self.retries = retries
        proxies = {"http": config.proxy, "https": config.proxy} if config.proxy else {}
        self.opener = build_opener(ProxyHandler(proxies))

    def __call__(self, filename: str, content: bytes, hint: str) -> VisionPage:
        encoded = base64.b64encode(content).decode("ascii")
        payload = {
            "model": self.config.model,
            "temperature": 0,
            "max_tokens": 2000,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": VISION_SYSTEM},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"文件名：{filename}；OCR 提示：{hint[:MAX_HINT_CHARS] or '无'}。"
                                "请描述图片内容并指出需人工核对之处"
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{_mime(filename)};base64,{encoded}"},
                        },
                    ],
                },
            ],
        }
        body = json.dumps(payload, ensure_ascii=False).encode()
        request = Request(
            f"{self.config.base_url}/v1/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
        )
        started = time.monotonic()
        for attempt in range(self.retries + 1):
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    data = json.load(response)
                break
            except HTTPError as error:
                code = error.code
                error.close()
                if code in (401, 403):
                    raise ServiceError(f"视觉模型服务拒绝访问（HTTP {code}），请检查密钥") from None
                if code not in self.RETRY_STATUS:
                    raise ModelError(f"视觉模型服务返回 HTTP {code}") from None
                if attempt == self.retries:
                    raise ServiceError(f"视觉模型服务暂不可用（HTTP {code}）") from None
            except (URLError, TimeoutError, OSError, HttpException, UnicodeDecodeError) as error:
                if attempt == self.retries:
                    reason = "超时" if isinstance(error, TimeoutError) else "网络不可用"
                    raise ServiceError(f"视觉模型服务{reason}") from None
            except json.JSONDecodeError:
                raise ModelError("视觉模型服务返回的不是 JSON") from None
            time.sleep(2**attempt)
        try:
            choice = data["choices"][0]
            usage = data.get("usage") or {}
            content = choice["message"]["content"] or ""
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                parsed = {"text": content}
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
            raise ModelError("视觉模型响应缺少必要字段或不是 JSON 对象") from None
        issues = parsed.get("issues") if isinstance(parsed.get("issues"), list) else []
        return VisionPage(
            text=str(parsed.get("text") or ""),
            engine=self.config.model,
            model=data.get("model") or self.config.model,
            issues=[str(item) for item in issues if str(item).strip()][:10],
            tokens=int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0),
            latencyMs=round((time.monotonic() - started) * 1000),
        )


def load_vision(env_file: Path = Path(".env")) -> VisionEngine | None:
    config = load_vision_config(env_file)
    return VisionClient(config) if config else None


def vision_for(store: "Store", report_id: int, engine: VisionEngine | None) -> VisionEngine | None:
    """按当前外发模式给视觉引擎包一层调用记录；严格模式返回 None，完全不调用"""
    if engine is None:
        return None
    if store.model_settings().disclosure == "严格":
        return None

    def observe(filename: str, content: bytes, hint: str) -> VisionPage:
        page = engine(filename, content, hint)
        store.log_report_call(
            report_id,
            page.tokens,
            {
                "system": f"本地视觉模型图像描述；{VISION_SYSTEM}",
                "user": (
                    f"图片：{filename}；OCR 提示：{hint[:MAX_HINT_CHARS] or '无'}；"
                    "原图不保存，调用记录不保存图片内容"
                ),
                "reply": page.text,
                "model": page.model or page.engine,
                "latencyMs": page.latencyMs,
                "promptTokens": page.tokens,
                "completionTokens": 0,
                "cachedPromptTokens": 0,
            },
        )
        return page

    return observe
