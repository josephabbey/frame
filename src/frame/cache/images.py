"""Two-tier (memory + disk) image cache with LRU eviction and stale fallback."""

import asyncio
import io
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

from PIL import Image as PILImage
from PIL import UnidentifiedImageError

from frame.web import WEB_CLIENT

from .disk import CacheStats, DiskCache, default_cache_dir

logger = logging.getLogger(__name__)

_UNSET: Any = object()


@dataclass(slots=True)
class _MemoryImageEntry:
  image: PILImage.Image
  stored_at: float
  size_bytes: int
  file_stamp: tuple[int, int] | None = None

  @property
  def age(self) -> float:
    return max(0.0, time.time() - self.stored_at)


def _decode_image(data: bytes) -> PILImage.Image:
  img = PILImage.open(io.BytesIO(data))
  img.load()
  return img


def _open_path_image(path: Path) -> PILImage.Image:
  with PILImage.open(path) as img:
    img.load()
    return img.copy()


def _estimate_image_bytes(img: PILImage.Image) -> int:
  return max(1, img.width * img.height * max(1, len(img.getbands())))


def _file_url_path(url: str) -> Path | None:
  parsed = urlparse(url)
  if parsed.scheme != "file":
    return None
  if parsed.netloc and parsed.netloc != "localhost":
    return None
  return Path(url2pathname(parsed.path))


def _stat_stamp(path: Path) -> tuple[int, int] | None:
  try:
    stat = path.stat()
    return (stat.st_mtime_ns, stat.st_size)
  except OSError:
    return None


class ImageCache:
  """Cache decoded images in memory and raw image bytes on disk."""

  def __init__(
    self,
    directory: Path | None = None,
    *,
    default_ttl: float | None = 7 * 24 * 3600.0,
    max_memory_entries: int = 16,
    max_memory_bytes: int = 64 * 1024 * 1024,
    max_disk_entries: int | None = 500,
    max_disk_bytes: int | None = 256 * 1024 * 1024,
    stale_on_error: bool = True,
    stale_ttl: float | None = None,
    refresh_timeout: float | None = None,
  ) -> None:
    if max_memory_entries < 0:
      raise ValueError("max_memory_entries must be non-negative")
    if max_memory_bytes < 0:
      raise ValueError("max_memory_bytes must be non-negative")
    if default_ttl is not None and default_ttl < 0:
      raise ValueError("default_ttl must be non-negative")
    if stale_ttl is not None and stale_ttl < 0:
      raise ValueError("stale_ttl must be non-negative")
    if refresh_timeout is not None and refresh_timeout < 0:
      raise ValueError("refresh_timeout must be non-negative")

    self.directory = directory or (default_cache_dir() / "images")
    self.default_ttl = default_ttl
    self.max_memory_entries = max_memory_entries
    self.max_memory_bytes = max_memory_bytes
    self.stale_on_error = stale_on_error
    self.stale_ttl = stale_ttl
    self.refresh_timeout = refresh_timeout

    self._disk = DiskCache(
      self.directory,
      max_entries=max_disk_entries,
      max_bytes=max_disk_bytes,
      file_extension=".img",
    )
    self._memory: OrderedDict[str, _MemoryImageEntry] = OrderedDict()
    self._memory_bytes = 0
    self._inflight: dict[str, asyncio.Task[PILImage.Image]] = {}
    self._global_generation = 0
    self._key_generations: dict[str, int] = {}

    self._memory_hits = 0
    self._disk_hits = 0
    self._stale_hits = 0
    self._misses = 0
    self._memory_evictions = 0

  def _generation_for(self, key: str) -> tuple[int, int]:
    return (self._global_generation, self._key_generations.get(key, 0))

  @staticmethod
  def _is_within_ttl(age: float, ttl: float | None) -> bool:
    return ttl is None or age <= ttl

  def _put_memory(
    self,
    key: str,
    image: PILImage.Image,
    stored_at: float,
    *,
    file_stamp: tuple[int, int] | None = None,
  ) -> None:
    if self.max_memory_entries == 0 or self.max_memory_bytes == 0:
      return
    size_bytes = _estimate_image_bytes(image)
    if size_bytes > self.max_memory_bytes:
      return

    previous = self._memory.pop(key, None)
    if previous is not None:
      self._memory_bytes = max(0, self._memory_bytes - previous.size_bytes)

    self._memory[key] = _MemoryImageEntry(
      image=image,
      stored_at=stored_at,
      size_bytes=size_bytes,
      file_stamp=file_stamp,
    )
    self._memory_bytes += size_bytes
    self._memory.move_to_end(key)

    while self._memory and (
      len(self._memory) > self.max_memory_entries
      or self._memory_bytes > self.max_memory_bytes
    ):
      _, evicted = self._memory.popitem(last=False)
      self._memory_bytes = max(0, self._memory_bytes - evicted.size_bytes)
      self._memory_evictions += 1

  async def get_path(
    self,
    path: Path,
    *,
    force_refresh: bool = False,
  ) -> PILImage.Image:
    """Load a local image path using the in-memory cache keyed by mtime and size."""
    resolved = path.resolve()
    key = f"path:{resolved}"
    stamp = await asyncio.to_thread(_stat_stamp, resolved)

    if not force_refresh:
      mem_entry = self._memory.get(key)
      if mem_entry is not None and mem_entry.file_stamp == stamp:
        self._memory.move_to_end(key)
        self._memory_hits += 1
        return mem_entry.image.copy()

    task = self._inflight.get(key)
    if task is None:
      task = asyncio.create_task(self._load_path_and_store(key, resolved, stamp))
      self._inflight[key] = task

    return (await asyncio.shield(task)).copy()

  async def _load_path_and_store(
    self,
    key: str,
    path: Path,
    stamp: tuple[int, int] | None,
  ) -> PILImage.Image:
    current_task = asyncio.current_task()
    start_gen = self._generation_for(key)
    try:
      img = await asyncio.to_thread(_open_path_image, path)
    finally:
      if current_task is not None and self._inflight.get(key) is current_task:
        self._inflight.pop(key, None)

    self._misses += 1
    if self._generation_for(key) == start_gen:
      self._put_memory(key, img, time.time(), file_stamp=stamp)
    return img

  async def get_image(
    self,
    url: str,
    *,
    cache_key: str | None = None,
    fetcher: Callable[[], Awaitable[bytes]] | None = None,
    ttl: float | None = _UNSET,
    stale_ttl: float | None = _UNSET,
    stale_on_error: bool | None = None,
    refresh_timeout: float | None = _UNSET,
    force_refresh: bool = False,
  ) -> PILImage.Image:
    """Return a cached or fetched ``PIL.Image.Image`` for *url*."""
    cache_key = cache_key or f"image:{sha256(bytes(url, 'utf-8'))}"
    effective_ttl = self.default_ttl if ttl is _UNSET else ttl
    effective_stale_ttl = self.stale_ttl if stale_ttl is _UNSET else stale_ttl
    effective_stale_on_error = (
      self.stale_on_error if stale_on_error is None else stale_on_error
    )
    effective_refresh_timeout = (
      self.refresh_timeout if refresh_timeout is _UNSET else refresh_timeout
    )
    fetch_bytes = (
      fetcher
      if fetcher is not None
      else (lambda: WEB_CLIENT.request(method="GET", url=url))
    )

    local_path = _file_url_path(url)
    if local_path is not None:
      stamp = await asyncio.to_thread(_stat_stamp, local_path)
      if not force_refresh:
        mem_entry = self._memory.get(cache_key)
        if (
          mem_entry is not None
          and mem_entry.file_stamp == stamp
          and self._is_within_ttl(mem_entry.age, effective_ttl)
        ):
          self._memory.move_to_end(cache_key)
          self._memory_hits += 1
          return mem_entry.image.copy()

      task = self._inflight.get(cache_key)
      if task is None:
        task = asyncio.create_task(
          self._fetch_and_store(
            cache_key,
            fetch_bytes,
            persist_to_disk=False,
            file_stamp=stamp,
            stale_image=None,
            stale_bytes=None,
            stale_age=None,
            refresh_timeout=None,
          )
        )
        self._inflight[cache_key] = task
      return (await asyncio.shield(task)).copy()

    stale_image: PILImage.Image | None = None
    stale_bytes: bytes | None = None
    stale_age: float | None = None

    mem_entry = self._memory.get(cache_key)
    if mem_entry is not None:
      if not force_refresh and self._is_within_ttl(mem_entry.age, effective_ttl):
        self._memory.move_to_end(cache_key)
        self._memory_hits += 1
        return mem_entry.image.copy()
      if effective_stale_on_error and self._is_within_ttl(
        mem_entry.age, effective_stale_ttl
      ):
        stale_image = mem_entry.image
        stale_age = mem_entry.age

    if stale_image is None or not force_refresh:
      disk_record = await self._disk.get(cache_key)
      if disk_record is not None:
        raw, stored_at = disk_record
        age = max(0.0, time.time() - stored_at)
        if not force_refresh and self._is_within_ttl(age, effective_ttl):
          try:
            img = await asyncio.to_thread(_decode_image, raw)
          except UnidentifiedImageError, OSError, ValueError, EOFError:
            logger.warning("Discarding corrupt image cache entry for %s", cache_key)
            await self._disk.delete(cache_key)
          else:
            self._put_memory(cache_key, img, stored_at)
            self._disk_hits += 1
            return img.copy()
        elif (
          stale_image is None
          and effective_stale_on_error
          and self._is_within_ttl(age, effective_stale_ttl)
        ):
          stale_bytes = raw
          stale_age = age

    has_stale = stale_image is not None or stale_bytes is not None
    task = self._inflight.get(cache_key)
    if task is None:
      task = asyncio.create_task(
        self._fetch_and_store(
          cache_key,
          fetch_bytes,
          persist_to_disk=True,
          file_stamp=None,
          stale_image=stale_image,
          stale_bytes=stale_bytes,
          stale_age=stale_age,
          refresh_timeout=effective_refresh_timeout if has_stale else None,
        )
      )
      self._inflight[cache_key] = task

    return (await asyncio.shield(task)).copy()

  async def _fetch_and_store(
    self,
    key: str,
    fetcher: Callable[[], Awaitable[bytes]],
    *,
    persist_to_disk: bool,
    file_stamp: tuple[int, int] | None,
    stale_image: PILImage.Image | None,
    stale_bytes: bytes | None,
    stale_age: float | None,
    refresh_timeout: float | None,
  ) -> PILImage.Image:
    current_task = asyncio.current_task()
    start_gen = self._generation_for(key)
    try:
      if refresh_timeout is not None:
        raw = await asyncio.wait_for(fetcher(), timeout=refresh_timeout)
      else:
        raw = await fetcher()
      img = await asyncio.to_thread(_decode_image, raw)
    except asyncio.CancelledError:
      raise
    except Exception as exc:
      if stale_image is not None:
        self._stale_hits += 1
        logger.warning(
          "Image fetch failed for %s (%s); serving stale memory cache (age=%.1fs)",
          key,
          exc,
          stale_age or 0.0,
        )
        return stale_image
      if stale_bytes is not None:
        try:
          img = await asyncio.to_thread(_decode_image, stale_bytes)
        except UnidentifiedImageError, OSError, ValueError, EOFError:
          await self._disk.delete(key)
        else:
          self._stale_hits += 1
          if self._generation_for(key) == start_gen:
            stored_at = time.time() - (stale_age or 0.0)
            self._put_memory(key, img, stored_at)
          logger.warning(
            "Image fetch failed for %s (%s); serving stale disk cache (age=%.1fs)",
            key,
            exc,
            stale_age or 0.0,
          )
          return img
      self._misses += 1
      raise
    finally:
      if current_task is not None and self._inflight.get(key) is current_task:
        self._inflight.pop(key, None)

    self._misses += 1
    if self._generation_for(key) == start_gen:
      now = time.time()
      self._put_memory(key, img, now, file_stamp=file_stamp)
      if persist_to_disk:
        await self._disk.put(key, raw, stored_at=now)
    return img

  async def invalidate(self, key: str) -> bool:
    """Remove *key* from memory and disk cache."""
    self._key_generations[key] = self._key_generations.get(key, 0) + 1
    self._inflight.pop(key, None)
    removed = self._memory.pop(key, None)
    if removed is not None:
      self._memory_bytes = max(0, self._memory_bytes - removed.size_bytes)
    removed_disk = await self._disk.delete(key)
    return removed is not None or removed_disk

  async def invalidate_prefix(self, prefix: str) -> int:
    """Remove all cached images whose keys start with *prefix*."""
    for key in list(self._inflight):
      if key.startswith(prefix):
        self._key_generations[key] = self._key_generations.get(key, 0) + 1
        self._inflight.pop(key, None)

    mem_keys = [key for key in self._memory if key.startswith(prefix)]
    for key in mem_keys:
      self._key_generations[key] = self._key_generations.get(key, 0) + 1
      removed = self._memory.pop(key, None)
      if removed is not None:
        self._memory_bytes = max(0, self._memory_bytes - removed.size_bytes)

    disk_removed = await self._disk.delete_prefix(prefix)
    return max(len(mem_keys), disk_removed)

  async def clear(self) -> int:
    """Clear all memory and disk cached images."""
    self._global_generation += 1
    self._key_generations.clear()
    self._inflight.clear()
    mem_count = len(self._memory)
    self._memory.clear()
    self._memory_bytes = 0
    disk_count = await self._disk.clear()
    return max(mem_count, disk_count)

  async def stats(self) -> CacheStats:
    """Return current image cache hit/miss and size metrics."""
    disk_entries, disk_bytes, disk_evictions = await self._disk.snapshot_stats()
    return CacheStats(
      memory_hits=self._memory_hits,
      disk_hits=self._disk_hits,
      stale_hits=self._stale_hits,
      misses=self._misses,
      evictions=self._memory_evictions + disk_evictions,
      entries=max(len(self._memory), disk_entries),
      size_bytes=disk_bytes,
    )


IMAGE_CACHE = ImageCache()
