"""Tests for image caching and data caching."""

import asyncio
import io
import os
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from material_color_utilities import theme_from_color
from PIL import Image as PILImage

from frame.cache import (
  DataCache,
  DiskCache,
  ImageCache,
)
from frame.data import (
  Account,
  AccountAPI,
  Calendar,
  CalendarAPI,
  CalendarEvent,
  CurrentWeather,
  DailyForecast,
  Location,
  OAuthToken,
  Photo,
  PhotoAlbum,
  PhotosAPI,
  Task,
  TaskList,
  TasksAPI,
  Weather,
  WeatherAPI,
  WeatherCondition,
)
from frame.layout.photos import full_bleed
from frame.ui import Image, render
from frame.utils import image as image_utils


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (24, 24)) -> bytes:
  buf = io.BytesIO()
  PILImage.new("RGB", size, color).save(buf, format="PNG")
  return buf.getvalue()


def test_disk_cache_persists_and_evicts_lru(tmp_path: Path):
  async def run() -> None:
    cache_dir = tmp_path / "disk"
    cache = DiskCache(cache_dir, max_entries=2, max_bytes=100)

    assert await cache.put("a", b"1" * 30, stored_at=10.0)
    assert await cache.put("b", b"2" * 30, stored_at=20.0)
    # Touch "a" so "b" becomes least recently used.
    hit_a = await cache.get("a")
    assert hit_a == (b"1" * 30, 10.0)

    # Adding "c" exceeds max_entries=2 and evicts "b".
    assert await cache.put("c", b"3" * 30, stored_at=30.0)
    assert await cache.get("b") is None
    assert await cache.get("a") is not None
    assert await cache.get("c") is not None

    # Adding "d" of size 60 keeps total_bytes <= 100 by evicting LRU ("a").
    assert await cache.put("d", b"4" * 60, stored_at=40.0)
    assert await cache.get("a") is None
    assert await cache.get("c") is not None
    assert await cache.get("d") is not None

    # Oversized single entry (> max_bytes) is rejected without wiping existing items.
    assert not await cache.put("huge", b"5" * 150)
    assert await cache.get("c") is not None
    assert await cache.get("d") is not None

    # A new instance on the same directory reloads persisted entries.
    reopened = DiskCache(cache_dir, max_entries=2, max_bytes=100)
    assert await reopened.get("c") == (b"3" * 30, 30.0)
    assert await reopened.get("d") == (b"4" * 60, 40.0)

    assert await reopened.delete_prefix("c") == 1
    assert await reopened.get("c") is None
    assert await reopened.clear() == 1
    assert await reopened.get("d") is None

  asyncio.run(run())


def test_disk_cache_cleans_corrupt_and_tmp_files(tmp_path: Path):
  async def run() -> None:
    cache_dir = tmp_path / "corrupt"
    cache_dir.mkdir(parents=True)
    (cache_dir / ".leftover.tmp").write_bytes(b"partial")
    (cache_dir / "deadbeef.meta").write_text("{not json", encoding="utf-8")
    (cache_dir / "deadbeef.bin").write_bytes(b"corrupt")
    (cache_dir / "orphan.bin").write_bytes(b"orphan")

    cache = DiskCache(cache_dir)
    assert await cache.get("missing") is None
    entries, size_bytes, _ = await cache.snapshot_stats()
    assert entries == 0
    assert size_bytes == 0
    assert list(cache_dir.iterdir()) == []

  asyncio.run(run())


def test_data_cache_ttl_disk_persistence_and_stale_fallback(tmp_path: Path):
  async def run() -> None:
    cache_dir = tmp_path / "data"
    cache = DataCache(cache_dir, default_ttl=60.0)
    calls = 0

    async def fetch_v1() -> dict[str, int]:
      nonlocal calls
      calls += 1
      return {"version": calls}

    assert await cache.get_or_fetch("item", fetch_v1) == {"version": 1}
    assert await cache.get_or_fetch("item", fetch_v1) == {"version": 1}
    assert calls == 1

    # Re-open from disk; should serve L2 disk hit without invoking fetcher.
    reopened = DataCache(cache_dir, default_ttl=60.0)
    assert await reopened.get_or_fetch("item", fetch_v1) == {"version": 1}
    assert calls == 1
    stats = await reopened.stats()
    assert stats.disk_hits == 1

    # Force expiry with ttl=0 and simulate upstream error -> serve stale cached value.
    async def failing_fetch() -> dict[str, int]:
      raise RuntimeError("upstream down")

    stale = await reopened.get_or_fetch("item", failing_fetch, ttl=0.0)
    assert stale == {"version": 1}
    stats = await reopened.stats()
    assert stats.stale_hits == 1

    # Exceeding stale_ttl causes error to propagate instead of serving expired stale data.
    await reopened.set("old", {"v": 99}, stored_at=time.time() - 200.0)
    with pytest.raises(RuntimeError, match="upstream down"):
      await reopened.get_or_fetch("old", failing_fetch, ttl=10.0, stale_ttl=50.0)

  asyncio.run(run())


def test_data_cache_refresh_timeout_falls_back_to_stale(tmp_path: Path):
  async def run() -> None:
    cache = DataCache(tmp_path / "data", default_ttl=0.0, refresh_timeout=0.02)
    await cache.set("slow", "cached-value", stored_at=time.time() - 10.0)

    async def hang() -> str:
      await asyncio.sleep(5.0)
      return "fresh-value"

    result = await cache.get_or_fetch("slow", hang)
    assert result == "cached-value"

  asyncio.run(run())


def test_data_cache_singleflight_and_invalidate_race(tmp_path: Path):
  async def run() -> None:
    cache = DataCache(tmp_path / "data")
    calls = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_fetch() -> str:
      nonlocal calls
      calls += 1
      started.set()
      await release.wait()
      return f"value-{calls}"

    t1 = asyncio.create_task(cache.get_or_fetch("shared", slow_fetch))
    t2 = asyncio.create_task(cache.get_or_fetch("shared", slow_fetch))
    await started.wait()
    release.set()

    r1, r2 = await asyncio.gather(t1, t2)
    assert r1 == "value-1"
    assert r2 == "value-1"
    assert calls == 1

    # Cancelling one waiter does not cancel the shared fetch for another waiter.
    started.clear()
    release.clear()
    t3 = asyncio.create_task(cache.get_or_fetch("shared2", slow_fetch))
    t4 = asyncio.create_task(cache.get_or_fetch("shared2", slow_fetch))
    await started.wait()
    t3.cancel()
    with pytest.raises(asyncio.CancelledError):
      await t3
    release.set()
    assert await t4 == "value-2"

    # Invalidate while a fetch is in-flight prevents stale fetch result from persisting.
    started.clear()
    release.clear()
    t5 = asyncio.create_task(cache.get_or_fetch("race", slow_fetch))
    await started.wait()
    await cache.invalidate("race")
    release.set()
    assert await t5 == "value-3"
    assert await cache.get("race") is None

  asyncio.run(run())


def test_image_cache_memory_disk_copies_and_stale_fallback(tmp_path: Path):
  async def run() -> None:
    cache_dir = tmp_path / "images"
    cache = ImageCache(
      cache_dir,
      default_ttl=60.0,
      max_memory_entries=2,
      max_disk_entries=4,
    )
    red_bytes = _png_bytes((255, 0, 0))
    fetches = 0

    async def fetch_red() -> bytes:
      nonlocal fetches
      fetches += 1
      return red_bytes

    img1 = await cache.get_image("https://example.com/red.png", fetcher=fetch_red)
    img2 = await cache.get_image("https://example.com/red.png", fetcher=fetch_red)
    assert fetches == 1
    assert img1.getpixel((0, 0)) == (255, 0, 0)
    # Callers receive independent copies so mutating one does not corrupt cache.
    img1.putpixel((0, 0), (0, 0, 0))
    assert img2.getpixel((0, 0)) == (255, 0, 0)

    # New ImageCache instance hits disk without re-fetching.
    reopened = ImageCache(cache_dir, default_ttl=60.0)
    img3 = await reopened.get_image("https://example.com/red.png", fetcher=fetch_red)
    assert fetches == 1
    assert img3.getpixel((0, 0)) == (255, 0, 0)
    assert (await reopened.stats()).disk_hits == 1

    # Corrupt upstream payload on refresh falls back to stale disk entry.
    async def bad_fetch() -> bytes:
      return b"not an image"

    stale_img = await reopened.get_image(
      "https://example.com/red.png",
      fetcher=bad_fetch,
      ttl=0.0,
    )
    assert stale_img.getpixel((0, 0)) == (255, 0, 0)
    assert (await reopened.stats()).stale_hits == 1

  asyncio.run(run())


def test_image_cache_local_file_skips_disk_copy_and_detects_edits(tmp_path: Path):
  async def run() -> None:
    photo_path = tmp_path / "photo.png"
    photo_path.write_bytes(_png_bytes((0, 255, 0)))

    cache_dir = tmp_path / "images"
    cache = ImageCache(cache_dir)
    fetches = 0

    async def fetch_local() -> bytes:
      nonlocal fetches
      fetches += 1
      return photo_path.read_bytes()

    url = photo_path.as_uri()
    first = await cache.get_image(url, fetcher=fetch_local)
    second = await cache.get_image(url, fetcher=fetch_local)
    assert fetches == 1
    assert first.getpixel((0, 0)) == (0, 255, 0)
    assert second.getpixel((0, 0)) == (0, 255, 0)
    # Local files must not be duplicated to the disk cache directory.
    assert (await cache.stats()).size_bytes == 0

    # Update local file and bump mtime -> cache invalidates automatically.
    photo_path.write_bytes(_png_bytes((0, 0, 255)))
    stat = photo_path.stat()
    os.utime(photo_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    third = await cache.get_image(url, fetcher=fetch_local)
    assert fetches == 2
    assert third.getpixel((0, 0)) == (0, 0, 255)

    # get_path caches local Path opens too.
    p1 = await cache.get_path(photo_path)
    p2 = await cache.get_path(photo_path)
    assert p1.getpixel((0, 0)) == (0, 0, 255)
    assert p2.getpixel((0, 0)) == (0, 0, 255)

  asyncio.run(run())


def test_full_bleed_and_image_element_use_image_cache_once(monkeypatch, tmp_path: Path):
  class FakeWebClient:
    def __init__(self, payload: bytes) -> None:
      self.payload = payload
      self.calls: list[str] = []

    async def request(self, method: str, url: str, **_kwargs) -> bytes:
      self.calls.append(url)
      return self.payload

  fake_web = FakeWebClient(_png_bytes((40, 120, 200), size=(80, 60)))
  test_cache = ImageCache(tmp_path / "img_cache")
  monkeypatch.setattr(image_utils, "WEB_CLIENT", fake_web)
  monkeypatch.setattr(image_utils, "IMAGE_CACHE", test_cache)

  async def run() -> None:
    photo = Photo(
      id="photo-123",
      source_url="https://example.com/base1=w2048-h2048",
    )
    scheme = theme_from_color("#6750a4").schemes.light
    # full_bleed fetches for theme_from_image, and render() draws Image(source=...).
    layout = await full_bleed([photo], scheme)
    rendered = await render(layout, 200, 120)
    assert rendered.size == (200, 120)
    assert len(fake_web.calls) == 1

    # Simulate Google Photos rotating baseUrl for the same Photo.id.
    rotated_photo = Photo(
      id="photo-123",
      source_url="https://example.com/base2=w2048-h2048",
    )
    layout2 = await full_bleed([rotated_photo], scheme)
    await render(layout2, 200, 120)
    assert len(fake_web.calls) == 1

  asyncio.run(run())


class FakePhotosProvider(PhotosAPI):
  def __init__(self) -> None:
    self.calls = 0
    self.fail = False

  async def list_albums(self) -> Sequence[PhotoAlbum]:
    self.calls += 1
    if self.fail:
      raise RuntimeError("offline")
    return [PhotoAlbum(id="alb1", title="Trip")]

  async def list_photos(
    self, *, album_id: str | None = None, limit: int | None = None
  ) -> Sequence[Photo]:
    self.calls += 1
    if self.fail:
      raise RuntimeError("offline")
    return [
      Photo(id="p1", source_url="https://example.com/p1.jpg", album_ids=("alb1",))
    ]

  async def get_album(self, album_id: str) -> PhotoAlbum:
    self.calls += 1
    if self.fail:
      raise RuntimeError("offline")
    return PhotoAlbum(id=album_id, title="Trip")

  async def get_photo(self, photo_id: str) -> Photo:
    self.calls += 1
    if self.fail:
      raise RuntimeError("offline")
    return Photo(id=photo_id, source_url="https://example.com/p1.jpg")


class FakeCalendarProvider(CalendarAPI):
  def __init__(self) -> None:
    self.calls = 0

  async def list_calendars(self) -> Sequence[Calendar]:
    self.calls += 1
    return [Calendar(id="primary", name="Main", is_primary=True)]

  async def list_events(
    self,
    starts_at: datetime,
    ends_at: datetime,
    *,
    calendar_ids: Sequence[str] | None = None,
  ) -> Sequence[CalendarEvent]:
    self.calls += 1
    return [
      CalendarEvent(
        id="ev1",
        calendar_id="primary",
        title="Sync",
        starts_at=starts_at,
        ends_at=ends_at,
      )
    ]


class FakeTasksProvider(TasksAPI):
  def __init__(self) -> None:
    self.calls = 0

  async def list_task_lists(self) -> Sequence[TaskList]:
    self.calls += 1
    return [TaskList(id="l1", name="Todo")]

  async def list_tasks(
    self, *, list_ids: Sequence[str] | None = None, include_completed: bool = False
  ) -> Sequence[Task]:
    self.calls += 1
    return [Task(id="t1", list_id="l1", title=f"Task ({include_completed})")]


class FakeWeatherProvider(WeatherAPI):
  def __init__(self) -> None:
    self.calls = 0

  async def get_weather(self, location: Location, *, days: int = 5) -> Weather:
    self.calls += 1
    return Weather(
      location=location,
      current=CurrentWeather(
        observed_at=datetime(2026, 12, 12, 12, 0, tzinfo=UTC),
        temperature_c=10.5,
        condition=WeatherCondition.CLEAR,
      ),
      forecast=(
        DailyForecast(
          date=date(2026, 12, 12),
          condition=WeatherCondition.CLEAR,
          high_c=12.0,
          low_c=6.0,
        ),
      ),
    )


class FakeAccountProvider(AccountAPI):
  def __init__(self) -> None:
    self.calls = 0

  async def get_account(self) -> Account:
    self.calls += 1
    return Account(id="u1", provider="google", display_name="Test User")

  def authorization_url(self) -> str:
    return "https://auth.example.com"

  async def refresh_token(self) -> OAuthToken:
    return OAuthToken(access_token="tok", token_type="Bearer")


def test_cached_method_decorator(tmp_path: Path):
  async def run() -> None:
    data_cache = DataCache(tmp_path / "providers")

    class Provider:
      calls = 0

      @data_cache.cached(
        key=lambda self, item: f"provider:item:{item}",
        ttl=60,
      )
      async def get(self, item: str) -> str:
        self.calls += 1
        return item

    provider = Provider()
    assert await provider.get("first") == "first"
    assert await provider.get("first") == "first"
    assert await provider.get("second") == "second"
    assert provider.calls == 2

  asyncio.run(run())
