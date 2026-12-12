from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum
from random import choice, choices

from material_color_utilities import DynamicScheme, theme_from_color

from frame.data import Photo
from frame.data.weather import Location
from frame.google import GOOGLE_CALENDAR_API, GOOGLE_PHOTOS_API, GOOGLE_TASKS_API
from frame.openmeteo import OPENMETEO_WEATHER_API
from frame.ui import Element, PaddingSides

from .calendar import calendar_layout
from .flow import flow_layout, phone_has_connected
from .photos import full_bleed, gallery_triptych
from .settings import LAYOUT_SETTINGS
from .tasks import tasks_layout
from .weather import weather_today_layout, weather_week_layout
from .wifi import wifi_connected, wifi_layout

default_scheme = theme_from_color(source="#FFC0CB").schemes.light

# TODO_PHOTOS_API = LOCAL_PHOTOS_API
TODO_PHOTOS_API = GOOGLE_PHOTOS_API
TODO_CALENDAR_API = GOOGLE_CALENDAR_API
TODO_TASKS_API = GOOGLE_TASKS_API
TODO_WEATHER_API = OPENMETEO_WEATHER_API


async def get_random_photos_from_random_album(n: int):
  albums = await TODO_PHOTOS_API.list_albums()
  album = choice(albums)

  photos = await TODO_PHOTOS_API.list_photos(album_id=album.id)
  return choices(photos, k=n)


class LAYOUTS(Enum):
  def __new__(cls, *args, **kwargs):
    value = len(cls.__members__) + 1
    obj = object.__new__(cls)
    obj._value_ = value
    return obj

  def __init__(
    self,
    func: Callable[[Sequence[Photo], DynamicScheme], Awaitable[Element]],
    num_photos: int = 0,
  ):
    self.func = func
    self.num_photos = num_photos

  FULL_BLEED = (full_bleed, 1)
  GALLERY_TRIPTYCH = (gallery_triptych, 3)


async def build_layout() -> Element:
  #   layout = weather_week_layout(
  #     default_scheme,
  #     today=date.today(),
  #     weather=await TODO_WEATHER_API.get_weather(
  #       Location(
  #         name="Home", longitude=51.501364, latitude=-0.1444703, timezone="Europe/London"
  #       ),
  #       days=7,
  #     ),
  #   )
  #   return PaddingSides(
  #     child=layout,
  #     scheme=default_scheme,
  #     inset_left=LAYOUT_SETTINGS.inset_left,
  #     inset_top=LAYOUT_SETTINGS.inset_top,
  #     inset_right=LAYOUT_SETTINGS.inset_right,
  #     inset_bottom=LAYOUT_SETTINGS.inset_bottom,
  #   )
  #
  #   layout = weather_today_layout(
  #     default_scheme,
  #     today=date.today(),
  #     weather=await TODO_WEATHER_API.get_weather(
  #       Location(
  #         name="Home", longitude=51.501364, latitude=-0.1444703, timezone="Europe/London"
  #       ),
  #       days=1,
  #     ),
  #   )
  #   return PaddingSides(
  #     child=layout,
  #     scheme=default_scheme,
  #     inset_left=LAYOUT_SETTINGS.inset_left,
  #     inset_top=LAYOUT_SETTINGS.inset_top,
  #     inset_right=LAYOUT_SETTINGS.inset_right,
  #     inset_bottom=LAYOUT_SETTINGS.inset_bottom,
  #   )
  #
  #   layout = tasks_layout(
  #     default_scheme,
  #     task_lists=await TODO_TASKS_API.list_task_lists(),
  #     tasks=await TODO_TASKS_API.list_tasks(),
  #   )
  #   return PaddingSides(
  #     child=layout,
  #     scheme=default_scheme,
  #     inset_left=LAYOUT_SETTINGS.inset_left,
  #     inset_top=LAYOUT_SETTINGS.inset_top,
  #     inset_right=LAYOUT_SETTINGS.inset_right,
  #     inset_bottom=LAYOUT_SETTINGS.inset_bottom,
  #   )
  #
  #   week_start = date.today() - timedelta(days=date.today().weekday())
  #   calendars = [
  #     *filter(
  #       lambda x: x.id in ["..."],
  #       await TODO_CALENDAR_API.list_calendars(),
  #     )
  #   ]
  #   layout = calendar_layout(
  #     default_scheme,
  #     week_start=week_start,
  #     calendars=calendars,
  #     events=await TODO_CALENDAR_API.list_events(
  #       datetime.combine(week_start, datetime.min.time(), tzinfo=UTC),
  #       datetime.combine(week_start + timedelta(days=7), datetime.min.time(), tzinfo=UTC),
  #       calendar_ids=[calendar.id for calendar in calendars],
  #     ),
  #     start_time=time(hour=6),
  #     end_time=time(hour=23),
  #     now=datetime.now(),
  #     color_overrides={"...": "#0000ff"},
  #   )
  #   return PaddingSides(
  #     child=layout,
  #     scheme=default_scheme,
  #     inset_left=LAYOUT_SETTINGS.inset_left,
  #     inset_top=LAYOUT_SETTINGS.inset_top,
  #     inset_right=LAYOUT_SETTINGS.inset_right,
  #     inset_bottom=LAYOUT_SETTINGS.inset_bottom,
  #   )

  if not await wifi_connected():
    layout = wifi_layout(default_scheme)
    return PaddingSides(
      child=layout,
      scheme=default_scheme,
      inset_left=LAYOUT_SETTINGS.inset_left,
      inset_top=LAYOUT_SETTINGS.inset_top,
      inset_right=LAYOUT_SETTINGS.inset_right,
      inset_bottom=LAYOUT_SETTINGS.inset_bottom,
    )

  if not await phone_has_connected():
    layout = flow_layout(default_scheme)
    return PaddingSides(
      child=layout,
      scheme=default_scheme,
      inset_left=LAYOUT_SETTINGS.inset_left,
      inset_top=LAYOUT_SETTINGS.inset_top,
      inset_right=LAYOUT_SETTINGS.inset_right,
      inset_bottom=LAYOUT_SETTINGS.inset_bottom,
    )

  considered_layouts = [LAYOUTS.FULL_BLEED, LAYOUTS.GALLERY_TRIPTYCH]
  layout = choice(considered_layouts)
  return PaddingSides(
    child=await layout.func(
      await get_random_photos_from_random_album(layout.num_photos), default_scheme
    ),
    scheme=default_scheme,
    inset_left=LAYOUT_SETTINGS.inset_left,
    inset_top=LAYOUT_SETTINGS.inset_top,
    inset_right=LAYOUT_SETTINGS.inset_right,
    inset_bottom=LAYOUT_SETTINGS.inset_bottom,
  )
