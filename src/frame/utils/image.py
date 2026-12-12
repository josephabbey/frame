import logging
from pathlib import Path

from PIL import Image

from frame.cache.images import IMAGE_CACHE
from frame.web import WEB_CLIENT

logger = logging.getLogger(__name__)


async def image_from_url(
  url: str,
  *,
  force_refresh: bool = False,
) -> Image.Image:
  """Load an image from *url* via the shared image cache."""
  logger.debug("Opening %s", url)
  return await IMAGE_CACHE.get_image(
    url,
    fetcher=lambda: WEB_CLIENT.request(method="GET", url=url),
    force_refresh=force_refresh,
  )


async def image_from_path(
  path: Path,
  *,
  force_refresh: bool = False,
) -> Image.Image:
  """Load a local image *path* via the shared in-memory image cache."""
  logger.debug("Opening %s", path)
  return await IMAGE_CACHE.get_path(path, force_refresh=force_refresh)
