import logging
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Self, cast

import aiofiles
from dacite import from_dict

from frame.loop import LOOP
from frame.utils import pickle

logger = logging.getLogger(__name__)


SETTINGS_PATH = (
  (Path(cast(str, os.environ.get("FRAME_SETTINGS_PATH"))))
  if ("FRAME_SETTINGS_PATH" in os.environ)
  else Path.home() / ".config/frame"
)

SETTINGS_PATH.mkdir(parents=True, exist_ok=True)

registry: list[Store] = []


def to_snake_case(text: str) -> str:
  return re.sub(
    "([a-z0-9])([A-Z])", r"\1_\2", re.sub("(.)([A-Z][a-z]+)", r"\1_\2", text)
  ).lower()


def to_title_case(text: str) -> str:
  return re.sub(
    "([a-z0-9])([A-Z])", r"\1 \2", re.sub("(.)([A-Z][a-z]+)", r"\1 \2", text)
  ).title()


@dataclass(slots=True)
class Store:
  _listeners: list[Callable[[Store], None]] = field(default_factory=list)

  def __post_init__(self):
    registry.append(self)

  @classmethod
  def name(cls):
    return to_title_case(cls.__name__)

  @classmethod
  def path(cls):
    return SETTINGS_PATH / f"{to_snake_case(cls.__name__)}.store"

  def to_dict(self) -> dict[str, Any]:
    ret = asdict(self)
    ret.pop("_listeners")
    return ret

  @classmethod
  def from_dict(cls, data: dict[str, Any]) -> Self:
    return from_dict(cls, data)

  def store(self) -> None:
    with self.path().open("wb") as f:
      pickle.dump(self, f)

  async def astore(self) -> None:
    """Persist without blocking the event loop."""
    async with aiofiles.open(self.path(), "wb") as f:
      await f.write(pickle.dumps(self))

  @classmethod
  def load(cls) -> Self:
    try:
      with cls.path().open("rb") as f:
        loaded = pickle.load_with_defaults(f)
        if isinstance(loaded, cls):
          logger.info(f"Loaded store: {cls.name()}")
          loaded.__post_init__()
          return loaded
        else:
          raise TypeError(f"Invalid Store for {cls.name()}")
    except FileNotFoundError:
      created = cls()
      created.store()
      logger.info(f"Created new store: {cls.name()}")
      return created

  @classmethod
  async def aload(cls) -> Self:
    """Load without blocking the event loop."""
    try:
      async with aiofiles.open(cls.path(), "rb") as f:
        loaded = pickle.loads_with_defaults(await f.read())
    except FileNotFoundError:
      created = cls()
      await created.astore()
      logger.info(f"Created new store: {cls.name()}")
      return created
    if isinstance(loaded, cls):
      logger.info(f"Loaded store: {cls.name()}")
      loaded.__post_init__()
      return loaded
    raise TypeError(f"Invalid Store for {cls.name()}")

  def __setattr__(self, key: str, value: Any):
    post_init = hasattr(self, key)
    super().__setattr__(key, value)
    if post_init:
      logger.info(f"Updated value {key} on {self.name()}")
      self._notify()
      # Persist off the event loop when one is running, otherwise synchronously.
      if LOOP.is_running():
        LOOP.create_task(self.astore())
      else:
        self.store()

  def add_listener(self, callback: Callable[[Any], None]) -> Callable[[], None]:
    """Register a callback for settings updates. Returns an unregister function."""

    def unsubscribe() -> None:
      if callback in self._listeners:
        self._listeners.remove(callback)

    self._listeners.append(callback)
    return unsubscribe

  def _notify(self) -> None:
    for listener in self._listeners:
      try:
        listener(self)
      except Exception:
        logger.debug("Store listener failed", exc_info=True)
