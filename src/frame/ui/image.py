import asyncio
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PIL import Image as PILImage

from frame.utils.image import image_from_path, image_from_url

from .drawing import Drawing
from .element import Element
from .shapes import Shape, shape_mask


class ImageFit(StrEnum):
  COVER = "cover"
  CONTAIN = "contain"
  FILL = "fill"


ImageSource = str | Path | PILImage.Image


def _fit_image(
  image: PILImage.Image,
  width: int,
  height: int,
  fit: ImageFit,
  focal_point: tuple[float, float],
  bgcolor: tuple[int, int, int],
) -> PILImage.Image:
  """Prepare an image for the render surface without touching the event loop."""
  image = image.convert("RGB")
  if fit == ImageFit.FILL:
    return image.resize((width, height), PILImage.Resampling.LANCZOS)

  factor = (
    max(width / image.width, height / image.height)
    if fit == ImageFit.COVER
    else min(width / image.width, height / image.height)
  )
  size = (max(1, round(image.width * factor)), max(1, round(image.height * factor)))
  resized = image.resize(size, PILImage.Resampling.LANCZOS)
  if fit == ImageFit.COVER:
    fx, fy = focal_point
    left = round((resized.width - width) * min(1, max(0, fx)))
    top = round((resized.height - height) * min(1, max(0, fy)))
    return resized.crop((left, top, left + width, top + height))

  fitted = PILImage.new("RGB", (width, height), bgcolor)
  fitted.paste(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
  return fitted


@dataclass(kw_only=True)
class Image(Element):
  """Photograph element with contain/cover scaling and optional focal point."""

  source: ImageSource
  fit: ImageFit = ImageFit.COVER
  focal_point: tuple[float, float] = (0.5, 0.5)
  shape: Shape | None = None

  async def draw(self, draw: Drawing, x: int, y: int, width: int, height: int) -> None:
    if width <= 0 or height <= 0:
      return
    image = (
      self.source.copy()
      if isinstance(self.source, PILImage.Image)
      else await image_from_path(self.source)
      if isinstance(self.source, Path)
      else await image_from_url(self.source)
    )
    fitted = await asyncio.to_thread(
      _fit_image,
      image,
      width,
      height,
      self.fit,
      self.focal_point,
      self.bgcolor(self.scheme),
    )
    mask = None
    if self.shape:
      mask = await asyncio.to_thread(
        shape_mask, (width, height), self.shape, scale=draw.frame_scale
      )
    draw._image.paste(fitted, (x, y), mask)
    if draw.photo_mask is not None:
      if mask is not None:
        draw.photo_mask.paste(255, (x, y), mask)
      else:
        draw.photo_mask.paste(255, (x, y, x + fitted.width, y + fitted.height))
