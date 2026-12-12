"""Layout submodule for Frame."""

from .build import build_layout
from .photos import editorial, full_bleed, gallery_triptych
from .tasks import TasksBoard, tasks_board_layout, tasks_layout
from .weather import (
  WeatherToday,
  WeatherWeek,
  weather_today_layout,
  weather_week_layout,
)
from .wifi import wifi_connected, wifi_layout

__all__ = [
  "TasksBoard",
  "WeatherToday",
  "WeatherWeek",
  "build_layout",
  "editorial",
  "full_bleed",
  "gallery_triptych",
  "tasks_board_layout",
  "tasks_layout",
  "weather_today_layout",
  "weather_week_layout",
  "wifi_connected",
  "wifi_layout",
]
