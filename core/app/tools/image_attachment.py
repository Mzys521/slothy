"""Validation for conversation images. / 会话图片附件校验。"""

from io import BytesIO
from pathlib import PurePath

from PIL import Image

IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024
IMAGE_TURN_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_EDGE = 8000
_FORMATS = {
    ".png": ("PNG", "image/png"),
    ".jpg": ("JPEG", "image/jpeg"),
    ".jpeg": ("JPEG", "image/jpeg"),
    ".webp": ("WEBP", "image/webp"),
    ".gif": ("GIF", "image/gif"),
}


def image_media_type(filename: str) -> str | None:
    """Return the supported media type for a filename. / 返回文件名对应的受支持图片类型。"""
    format_info = _FORMATS.get(PurePath(filename).suffix.lower())
    return format_info[1] if format_info else None


def read_image_attachment(filename: str, data: bytes) -> bytes:
    """Check format, dimensions and decodability before preserving the original bytes.
    / 校验格式、尺寸和可解码性，再保存原始图片字节。
    """
    expected = _FORMATS[PurePath(filename).suffix.lower()][0]
    try:
        with Image.open(BytesIO(data), formats=[expected]) as image:
            width, height = image.size
            if max(width, height) > MAX_IMAGE_EDGE or width * height > MAX_IMAGE_PIXELS:
                raise ValueError("Image dimensions are too large.")
            if getattr(image, "is_animated", False):
                raise ValueError("Use a still image.")
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("The image is invalid or does not match its extension.") from error
    return data
