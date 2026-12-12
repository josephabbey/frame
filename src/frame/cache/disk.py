"""Bounded, crash-safe on-disk LRU blob store."""

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import aiofiles

logger = logging.getLogger(__name__)

_MTIME_TOUCH_INTERVAL_S = 60.0


def default_cache_dir() -> Path:
  """Return the default cache directory for Frame."""
  if env_path := os.environ.get("FRAME_CACHE_PATH"):
    return Path(env_path)
  xdg_cache = os.environ.get("XDG_CACHE_HOME")
  base = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
  return base / "frame"


@dataclass(slots=True)
class CacheStats:
  """Runtime counters and size metrics for a cache instance."""

  memory_hits: int = 0
  disk_hits: int = 0
  stale_hits: int = 0
  misses: int = 0
  evictions: int = 0
  entries: int = 0
  size_bytes: int = 0

  @property
  def hits(self) -> int:
    return self.memory_hits + self.disk_hits + self.stale_hits


@dataclass(slots=True)
class _DiskEntry:
  key: str
  digest: str
  stored_at: float
  last_accessed: float
  size: int


def _key_digest(key: str) -> str:
  return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _write_file_atomic(target: Path, data: bytes) -> None:
  tmp_path = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
  try:
    with tmp_path.open("wb") as handle:
      handle.write(data)
      handle.flush()
    os.replace(tmp_path, target)
  except BaseException:
    tmp_path.unlink(missing_ok=True)
    raise


def _unlink_if_exists(path: Path) -> None:
  try:
    path.unlink(missing_ok=True)
  except OSError:
    logger.debug("Failed to remove cache file %s", path, exc_info=True)


def _touch_mtime(path: Path, timestamp: float) -> None:
  try:
    os.utime(path, (timestamp, timestamp))
  except OSError:
    pass


class DiskCache:
  """Persistent key-to-bytes store with atomic writes and LRU eviction."""

  def __init__(
    self,
    directory: Path,
    *,
    max_entries: int | None = None,
    max_bytes: int | None = None,
    file_extension: str = ".bin",
  ) -> None:
    if max_entries is not None and max_entries < 0:
      raise ValueError("max_entries must be non-negative")
    if max_bytes is not None and max_bytes < 0:
      raise ValueError("max_bytes must be non-negative")
    if not file_extension.startswith("."):
      raise ValueError("file_extension must start with '.'")

    self.directory = directory
    self.max_entries = max_entries
    self.max_bytes = max_bytes
    self.file_extension = file_extension

    self._entries: OrderedDict[str, _DiskEntry] = OrderedDict()
    self._total_bytes = 0
    self._evictions = 0
    self._loaded = False
    self._lock = asyncio.Lock()

  def _data_path(self, digest: str) -> Path:
    return self.directory / f"{digest}{self.file_extension}"

  def _meta_path(self, digest: str) -> Path:
    return self.directory / f"{digest}.meta"

  def _scan_directory(self) -> None:
    self.directory.mkdir(parents=True, exist_ok=True)
    discovered: list[tuple[float, _DiskEntry]] = []
    valid_digests: set[str] = set()

    for path in list(self.directory.iterdir()):
      name = path.name
      if name.startswith(".") and name.endswith(".tmp"):
        _unlink_if_exists(path)
        continue
      if not name.endswith(".meta"):
        continue

      digest = name[:-5]
      data_path = self._data_path(digest)
      if not data_path.is_file():
        _unlink_if_exists(path)
        continue

      try:
        meta = json.loads(path.read_text("utf-8"))
        key = meta["key"]
        stored_at = float(meta["stored_at"])
        stat = data_path.stat()
        size = stat.st_size
        meta_stat = path.stat()
        last_accessed = meta_stat.st_mtime
        if not isinstance(key, str):
          raise TypeError("Invalid cache key in metadata")
      except (OSError, ValueError, TypeError, KeyError):
        _unlink_if_exists(path)
        _unlink_if_exists(data_path)
        continue

      valid_digests.add(digest)
      discovered.append(
        (
          last_accessed,
          _DiskEntry(
            key=key,
            digest=digest,
            stored_at=stored_at,
            last_accessed=last_accessed,
            size=size,
          ),
        )
      )

    # Remove orphaned data files without metadata.
    for path in list(self.directory.iterdir()):
      if path.name.endswith(self.file_extension):
        digest = path.name[: -len(self.file_extension)]
        if digest not in valid_digests:
          _unlink_if_exists(path)

    discovered.sort(key=lambda item: item[0])
    self._entries.clear()
    self._total_bytes = 0
    for _, entry in discovered:
      self._entries[entry.key] = entry
      self._total_bytes += entry.size

    self._evict_sync()
    self._loaded = True

  async def _ensure_loaded(self) -> None:
    if self._loaded:
      return
    await asyncio.to_thread(self._scan_directory)

  def _remove_entry_sync(self, key: str) -> bool:
    entry = self._entries.pop(key, None)
    if entry is None:
      return False
    self._total_bytes = max(0, self._total_bytes - entry.size)
    _unlink_if_exists(self._meta_path(entry.digest))
    _unlink_if_exists(self._data_path(entry.digest))
    return True

  def _evict_sync(self) -> int:
    evicted = 0
    while self._entries:
      over_entries = (
        self.max_entries is not None and len(self._entries) > self.max_entries
      )
      over_bytes = self.max_bytes is not None and self._total_bytes > self.max_bytes
      if not (over_entries or over_bytes):
        break
      oldest_key, _ = next(iter(self._entries.items()))
      if self._remove_entry_sync(oldest_key):
        evicted += 1
        self._evictions += 1
    return evicted

  async def get(self, key: str) -> tuple[bytes, float] | None:
    """Return ``(payload_bytes, stored_at)`` for *key*, or ``None`` on miss."""
    async with self._lock:
      await self._ensure_loaded()
      entry = self._entries.get(key)
      if entry is None:
        return None
      data_path = self._data_path(entry.digest)
      meta_path = self._meta_path(entry.digest)

    try:
      async with aiofiles.open(data_path, "rb") as handle:
        data = await handle.read()
    except OSError:
      async with self._lock:
        self._remove_entry_sync(key)
      return None

    now = time.time()
    async with self._lock:
      current = self._entries.get(key)
      if current is not None and current.digest == entry.digest:
        self._entries.move_to_end(key)
        if now - current.last_accessed >= _MTIME_TOUCH_INTERVAL_S:
          current.last_accessed = now
          await asyncio.to_thread(_touch_mtime, meta_path, now)
      return data, entry.stored_at

  async def put(
    self,
    key: str,
    data: bytes,
    *,
    stored_at: float | None = None,
  ) -> bool:
    """Persist *data* under *key*, enforcing entry and byte budgets."""
    size = len(data)
    if self.max_entries == 0:
      return False
    if self.max_bytes is not None and size > self.max_bytes:
      return False

    timestamp = time.time() if stored_at is None else stored_at
    digest = _key_digest(key)
    meta_bytes = json.dumps(
      {"key": key, "stored_at": timestamp, "size": size},
      separators=(",", ":"),
    ).encode("utf-8")

    async with self._lock:
      await self._ensure_loaded()
      data_path = self._data_path(digest)
      meta_path = self._meta_path(digest)

      def write_entry() -> None:
        _write_file_atomic(data_path, data)
        _write_file_atomic(meta_path, meta_bytes)
        if stored_at is not None:
          _touch_mtime(meta_path, timestamp)

      await asyncio.to_thread(write_entry)

      previous = self._entries.pop(key, None)
      if previous is not None:
        self._total_bytes = max(0, self._total_bytes - previous.size)

      self._entries[key] = _DiskEntry(
        key=key,
        digest=digest,
        stored_at=timestamp,
        last_accessed=timestamp,
        size=size,
      )
      self._total_bytes += size
      await asyncio.to_thread(self._evict_sync)
      return True

  async def delete(self, key: str) -> bool:
    """Remove a single cached entry from disk."""
    async with self._lock:
      await self._ensure_loaded()
      return await asyncio.to_thread(self._remove_entry_sync, key)

  async def delete_prefix(self, prefix: str) -> int:
    """Remove all cached entries whose keys start with *prefix*."""
    async with self._lock:
      await self._ensure_loaded()
      keys = [key for key in self._entries if key.startswith(prefix)]
      if not keys:
        return 0

      def remove_all() -> int:
        removed = 0
        for key in keys:
          if self._remove_entry_sync(key):
            removed += 1
        return removed

      return await asyncio.to_thread(remove_all)

  async def clear(self) -> int:
    """Remove all cached entries from disk."""
    async with self._lock:
      await self._ensure_loaded()
      keys = list(self._entries)
      if not keys:
        return 0

      def remove_all() -> int:
        removed = 0
        for key in keys:
          if self._remove_entry_sync(key):
            removed += 1
        return removed

      return await asyncio.to_thread(remove_all)

  async def snapshot_stats(self) -> tuple[int, int, int]:
    """Return ``(entries, size_bytes, evictions)``."""
    async with self._lock:
      await self._ensure_loaded()
      return len(self._entries), self._total_bytes, self._evictions
