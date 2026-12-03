"""Resolve and verify input image support for the selected model. / 检测所选模型的图片输入能力。"""

import asyncio
import base64
import re
from io import BytesIO
from random import sample
from urllib.parse import urlsplit

from langchain_core.messages import HumanMessage
from PIL import Image

_OFFICIAL_INPUT = {
    "api.deepseek.com": {
        "deepseek-flash": True,
        "deepseek-v4-flash": True,
        "deepseek-v4-flash-vision-exp": True,
        "deepseek-v4-pro": False,
    },
    "api.xiaomimimo.com": {
        "mimo-v2.6-flash": True,
        "mimo-v2.6-pro": True,
        "mimo-v2.6-pro-ultraspeed": True,
    },
}
_TEST_COLORS = ("red", "green", "blue", "yellow", "white", "black")
_COLOR_WORDS = re.compile(r"\b(?:" + "|".join(_TEST_COLORS) + r")\b")
_IMAGE_REJECTION = re.compile(
    r"(image|vision|multimodal).{0,80}(not supported|unsupported|not permitted|"
    r"not allowed|unavailable)"
    r"|(does not support|doesn't support|unsupported).{0,80}(image|vision|multimodal)"
    r"|(?:only supports?|supports? only)\s+(?:text|plain text)"
    r"|image url.{0,40}only supported by certain models"
)


def documented_image_input(model_id: str, base_url: str) -> bool | None:
    """Apply documented capabilities to official endpoints. / 仅对官方地址使用已知能力。"""
    return _OFFICIAL_INPUT.get(urlsplit(base_url).hostname or "", {}).get(model_id)


def discovered_image_input(metadata: dict) -> bool | None:
    """Read explicit input modalities from provider metadata. / 从服务商目录读取输入模态。"""
    architecture = metadata.get("architecture")
    for item in (metadata, architecture if isinstance(architecture, dict) else {}):
        modalities = item.get("input_modalities")
        if isinstance(modalities, list) and modalities and all(
            isinstance(value, str) for value in modalities
        ):
            return "image" in {value.lower() for value in modalities}
        if type(item.get("supports_image_input")) is bool:
            return item["supports_image_input"]
    return None


def image_block(data: bytes, media_type: str) -> dict:
    """Build an image block understood by the OpenAI and Anthropic adapters.
    / 生成 OpenAI 和 Anthropic 适配器支持的图片块。
    """
    url = f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"
    return {"type": "image_url", "image_url": {"url": url}}


def rejects_image_input(error: Exception) -> bool:
    """Recognize explicit modality rejection, leaving other provider failures intact.
    / 仅识别明确的模态拒绝，其他服务商错误正常传播。
    """
    status = getattr(error, "status_code", None) or getattr(
        getattr(error, "response", None), "status_code", None
    )
    if status not in {400, 415, 422}:
        return False
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        details = body.get("error", body)
        if isinstance(details, dict):
            text = " ".join(str(details.get(field) or "") for field in ("code", "message"))
        else:
            text = str(details)
    else:
        text = str(error)
    text = text[:4000].lower().replace("_", " ")
    if re.search(r"image (format|size|dimensions|resolution)|image/(jpeg|png|gif|webp)", text):
        return False
    return bool(_IMAGE_REJECTION.search(text))


class ImageCapabilities:
    """Cache verified capabilities until providers reload. / 缓存探测结果直到服务商重载。"""

    def __init__(self):
        self._results: dict[str, bool] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def known(self, model_id: str, declared: bool | None) -> bool | None:
        return self._results.get(model_id, declared)

    def reject(self, model_id: str) -> None:
        self._results[model_id] = False

    async def detect(self, model_id: str, declared: bool | None, model) -> bool | None:
        """Probe unknown models using a synthetic image and validate the answer.
        / 用生成的测试图探测未知型号，并核对模型识别到的色条顺序。
        """
        known = self.known(model_id, declared)
        if known is not None:
            return known
        async with self._locks.setdefault(model_id, asyncio.Lock()):
            known = self.known(model_id, declared)
            if known is not None:
                return known
            colors = sample(_TEST_COLORS, 3)
            image = Image.new("RGB", (288, 96))
            for index, color in enumerate(colors):
                image.paste(color, (index * 96, 0, (index + 1) * 96, 96))
            buffer = BytesIO()
            image.save(buffer, "PNG")
            question = (
                "Name the three vertical color bands from left to right. "
                "Reply with three English color words."
            )
            message = HumanMessage(content=[
                {"type": "text", "text": question},
                image_block(buffer.getvalue(), "image/png"),
            ])
            try:
                async with asyncio.timeout(15):
                    response = await model.ainvoke(
                        [message], config={"tags": ["nostream"]}, max_tokens=128
                    )
            except Exception as error:
                if rejects_image_input(error):
                    self.reject(model_id)
                    return False
                return None
            if _COLOR_WORDS.findall(getattr(response, "text", "").lower()) == colors:
                self._results[model_id] = True
                return True
            return None
