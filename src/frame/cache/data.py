"""In-memory + on-disk data cache with TTL, singleflight, and stale fallback."""

import asyncio
import functools
import inspect
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from frame.utils import pickle

from .disk import CacheStats, DiskCache, default_cache_dir

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")
T = TypeVar("T")

_UNSET: Any = object()


@dataclass(slots=True)
class _MemoryEntry:
  value: Any
  stored_at: float


@dataclass(slots=True)
class _LookupResult:
  value: Any
  stored_at: float
  from_memory: bool

  @property
  def age(self) -> float:
    return max(0.0, time.time() - self.stored_at)


class DataCache:
  """Two-tier (memory + disk) cache for structured data objects."""

  def __init__(
    self,
    directory: Path | None = None,
    *,
    default_ttl: float | None = 300.0,
    max_memory_entries: int = 256,
    max_disk_entries: int | None = 1000,
    max_disk_bytes: int | None = 32 * 1024 * 1024,
    stale_on_error: bool = True,
    stale_ttl: float | None = None,
    refresh_timeout: float | None = None,
  ) -> None:
    if max_memory_entries < 0:
      raise ValueError("max_memory_entries must be non-negative")
    if default_ttl is not None and default_ttl < 0:
      raise ValueError("default_ttl must be non-negative")
    if stale_ttl is not None and stale_ttl < 0:
      raise ValueError("stale_ttl must be non-negative")
    if refresh_timeout is not None and refresh_timeout < 0:
      raise ValueError("refresh_timeout must be non-negative")

    self.directory = directory or (default_cache_dir() / "data")
    self.default_ttl = default_ttl
    self.max_memory_entries = max_memory_entries
    self.stale_on_error = stale_on_error
    self.stale_ttl = stale_ttl
    self.refresh_timeout = refresh_timeout

    self._disk = DiskCache(
      self.directory,
      max_entries=max_disk_entries,
      max_bytes=max_disk_bytes,
      file_extension=".pkl",
    )
    self._memory: OrderedDict[str, _MemoryEntry] = OrderedDict()
    self._inflight: dict[str, asyncio.Task[Any]] = {}
    self._global_generation = 0
    self._key_generations: dict[str, int] = {}

    self._memory_hits = 0
    self._disk_hits = 0
    self._stale_hits = 0
    self._misses = 0
    self._memory_evictions = 0

  def _generation_for(self, key: str) -> tuple[int, int]:
    return (self._global_generation, self._key_generations.get(key, 0))

  def _put_memory(self, key: str, value: Any, stored_at: float) -> None:
    if self.max_memory_entries == 0:
      return
    self._memory[key] = _MemoryEntry(value=value, stored_at=stored_at)
    self._memory.move_to_end(key)
    while len(self._memory) > self.max_memory_entries:
      self._memory.popitem(last=False)
      self._memory_evictions += 1

  async def _lookup(self, key: str) -> _LookupResult | None:
    mem_entry = self._memory.get(key)
    if mem_entry is not None:
      self._memory.move_to_end(key)
      return _LookupResult(
        value=mem_entry.value,
        stored_at=mem_entry.stored_at,
        from_memory=True,
      )

    disk_record = await self._disk.get(key)
    if disk_record is None:
      return None

    raw, stored_at = disk_record
    try:
      value = pickle.loads_with_defaults(raw)
    except (
      EOFError,
      pickle.UnpicklingError,
      AttributeError,
      ImportError,
      TypeError,
      ValueError,
    ):
      logger.warning("Discarding corrupt data cache entry for %s", key, exc_info=True)
      await self._disk.delete(key)
      return None

    self._put_memory(key, value, stored_at)
    return _LookupResult(value=value, stored_at=stored_at, from_memory=False)

  @staticmethod
  def _is_within_ttl(age: float, ttl: float | None) -> bool:
    return ttl is None or age <= ttl

  async def get(
    self,
    key: str,
    *,
    ttl: float | None = _UNSET,
    allow_stale: bool = False,
  ) -> Any | None:
    """Return cached value for *key*, or ``None`` if absent or expired."""
    effective_ttl = self.default_ttl if ttl is _UNSET else ttl
    found = await self._lookup(key)
    if found is None:
      return None
    if self._is_within_ttl(found.age, effective_ttl):
      if found.from_memory:
        self._memory_hits += 1
      else:
        self._disk_hits += 1
      return found.value
    if allow_stale:
      self._stale_hits += 1
      return found.value
    return None

  async def set(
    self,
    key: str,
    value: Any,
    *,
    stored_at: float | None = None,
  ) -> None:
    """Store *value* in memory and disk cache."""
    timestamp = time.time() if stored_at is None else stored_at
    self._put_memory(key, value, timestamp)
    try:
      encoded = pickle.dumps(value)
    except (pickle.PicklingError, TypeError) as exc:
      logger.warning("Could not serialize data cache entry %s: %s", key, exc)
      return
    await self._disk.put(key, encoded, stored_at=timestamp)

  async def get_or_fetch(
    self,
    key: str,
    fetcher: Callable[[], Awaitable[T]],
    *,
    ttl: float | None = _UNSET,
    stale_ttl: float | None = _UNSET,
    stale_on_error: bool | None = None,
    refresh_timeout: float | None = _UNSET,
    force_refresh: bool = False,
  ) -> T:
    """Return fresh cached value or coalesce an upstream fetch via *fetcher*."""
    effective_ttl = self.default_ttl if ttl is _UNSET else ttl
    effective_stale_ttl = self.stale_ttl if stale_ttl is _UNSET else stale_ttl
    effective_stale_on_error = (
      self.stale_on_error if stale_on_error is None else stale_on_error
    )
    effective_refresh_timeout = (
      self.refresh_timeout if refresh_timeout is _UNSET else refresh_timeout
    )

    found = await self._lookup(key)
    if (
      found is not None
      and not force_refresh
      and self._is_within_ttl(found.age, effective_ttl)
    ):
      if found.from_memory:
        self._memory_hits += 1
      else:
        self._disk_hits += 1
      return found.value

    can_use_stale = (
      found is not None
      and effective_stale_on_error
      and self._is_within_ttl(found.age, effective_stale_ttl)
    )

    task = self._inflight.get(key)
    if task is None:
      task = asyncio.create_task(
        self._fetch_and_store(
          key,
          fetcher,
          stale_result=found if can_use_stale else None,
          refresh_timeout=effective_refresh_timeout if can_use_stale else None,
        )
      )
      self._inflight[key] = task

    return await asyncio.shield(task)

  async def _fetch_and_store(
    self,
    key: str,
    fetcher: Callable[[], Awaitable[T]],
    *,
    stale_result: _LookupResult | None,
    refresh_timeout: float | None,
  ) -> T:
    current_task = asyncio.current_task()
    start_gen = self._generation_for(key)
    try:
      if refresh_timeout is not None:
        value = await asyncio.wait_for(fetcher(), timeout=refresh_timeout)
      else:
        value = await fetcher()
    except asyncio.CancelledError:
      raise
    except Exception as exc:
      if stale_result is not None:
        self._stale_hits += 1
        logger.warning(
          "Data fetch failed for %s (%s); serving stale cache (age=%.1fs)",
          key,
          exc,
          stale_result.age,
        )
        return stale_result.value
      self._misses += 1
      raise
    finally:
      if current_task is not None and self._inflight.get(key) is current_task:
        self._inflight.pop(key, None)

    self._misses += 1
    if self._generation_for(key) == start_gen:
      await self.set(key, value)
    return value

  async def invalidate(self, key: str) -> bool:
    """Remove *key* from memory and disk cache."""
    self._key_generations[key] = self._key_generations.get(key, 0) + 1
    self._inflight.pop(key, None)
    removed_mem = self._memory.pop(key, None) is not None
    removed_disk = await self._disk.delete(key)
    return removed_mem or removed_disk

  async def invalidate_prefix(self, prefix: str) -> int:
    """Remove all entries whose keys start with *prefix*."""
    for key in list(self._inflight):
      if key.startswith(prefix):
        self._key_generations[key] = self._key_generations.get(key, 0) + 1
        self._inflight.pop(key, None)

    removed_mem_keys = [key for key in self._memory if key.startswith(prefix)]
    for key in removed_mem_keys:
      self._key_generations[key] = self._key_generations.get(key, 0) + 1
      self._memory.pop(key, None)

    removed_disk = await self._disk.delete_prefix(prefix)
    return max(len(removed_mem_keys), removed_disk)

  async def clear(self) -> int:
    """Clear all memory and disk entries."""
    self._global_generation += 1
    self._key_generations.clear()
    self._inflight.clear()
    mem_count = len(self._memory)
    self._memory.clear()
    disk_count = await self._disk.clear()
    return max(mem_count, disk_count)

  def cached(
    self,
    key: str | Callable[..., str] | None = None,
    *,
    ttl: float | None = _UNSET,
    stale_ttl: float | None = _UNSET,
    stale_on_error: bool | None = None,
    refresh_timeout: float | None = _UNSET,
  ) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Decorate an async function or method to cache its return value."""
    return cached(
      key,
      cache=self,
      ttl=ttl,
      stale_ttl=stale_ttl,
      stale_on_error=stale_on_error,
      refresh_timeout=refresh_timeout,
    )

  async def stats(self) -> CacheStats:
    """Return current cache hit/miss and size metrics."""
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


def _default_cache_key(
  func: Callable[..., Any],
  args: tuple[Any, ...],
  kwargs: dict[str, Any],
) -> str:
  sig = inspect.signature(func)
  bound = sig.bind(*args, **kwargs)
  bound.apply_defaults()
  arguments = dict(bound.arguments)
  params = list(sig.parameters)
  if params and params[0] in ("self", "cls"):
    arguments.pop(params[0], None)
  encoded = json.dumps(arguments, default=repr, sort_keys=True, separators=(",", ":"))
  return f"{func.__module__}.{func.__qualname__}:{encoded}"


def provider_cache_key(
  provider: str, method: str, *args: Any, **kwargs: Any
) -> str:
  """Build a stable key for a provider method and its request arguments."""
  encoded = json.dumps(
    [args, kwargs], default=repr, sort_keys=True, separators=(",", ":")
  )
  return f"{provider}:{method}:{encoded}"


def cached(
  key: str | Callable[..., str] | None = None,
  *,
  cache: DataCache | None = None,
  ttl: float | None = _UNSET,
  stale_ttl: float | None = _UNSET,
  stale_on_error: bool | None = None,
  refresh_timeout: float | None = _UNSET,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
  """Decorate an async function or provider method to cache results in ``DataCache``.

  ``key`` may be a static string, a callable receiving the same arguments as the
  decorated function/method (including ``self`` for methods), or ``None`` to
  derive a key from the function name and bound arguments.
  """

  def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    @functools.wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
      target_cache = cache if cache is not None else DATA_CACHE
      if isinstance(key, str):
        cache_key = key
      elif callable(key):
        cache_key = key(*args, **kwargs)
      else:
        cache_key = _default_cache_key(func, args, kwargs)
      return await target_cache.get_or_fetch(
        cache_key,
        lambda: func(*args, **kwargs),
        ttl=ttl,
        stale_ttl=stale_ttl,
        stale_on_error=stale_on_error,
        refresh_timeout=refresh_timeout,
      )

    return wrapper

  return decorator


DATA_CACHE = DataCache()
