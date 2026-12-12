"""A compact seven-day calendar layout with Google Calendar-style event blocks."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from material_color_utilities import DynamicScheme
from PIL import ImageColor, ImageFont

from frame.data.calendar import Calendar, CalendarEvent
from frame.ui import OUTLINE_VARIANT, Element, load_font
from frame.ui.drawing import Drawing


def _color(value: str | None, fallback: str) -> str:
  if not value:
    return fallback
  try:
    # Pillow accepts #RGB/#RRGGBB and named colors.
    return value
  except ValueError:
    return fallback


def _contrasting_text_color(background: str, fallback: str) -> str:
  """Pick black or white for the stronger contrast against an event fill."""
  try:
    red, green, blue = ImageColor.getrgb(background)[:3]
  except TypeError, ValueError:
    return fallback

  def luminance(channel: int) -> float:
    value = channel / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

  lightness = (
    0.2126 * luminance(red) + 0.7152 * luminance(green) + 0.0722 * luminance(blue)
  )
  black_contrast = (lightness + 0.05) / 0.05
  white_contrast = 1.05 / (lightness + 0.05)
  return "#000000" if black_contrast >= white_contrast else "#FFFFFF"


@dataclass(kw_only=True)
class CalendarWeek(Element):
  """Render a Monday-first week. Events crossing midnight are clipped per day."""

  week_start: date
  events: Sequence[CalendarEvent]
  calendars: Sequence[Calendar] = ()
  color_overrides: Mapping[str, str] = field(default_factory=dict)
  start_time: time | None = None
  end_time: time | None = None
  # Kept as aliases for callers using the original hour-based settings.
  start_hour: int = 0
  end_hour: int = 24
  hour_height: int = 48
  header_height: int = 72
  all_day_height: int = 48
  show_weekend: bool = True
  now: datetime | None = None

  def __post_init__(self) -> None:
    if self.start_time is None:
      self.start_time = time(self.start_hour)
    if self.end_time is None:
      self.end_time = time(0) if self.end_hour == 24 else time(self.end_hour)
    if self.start_time.tzinfo is not None or self.end_time.tzinfo is not None:
      raise ValueError("start_time and end_time must be timezone-free wall times")
    if self.start_minutes >= self.end_minutes:
      raise ValueError("start_time must be before end_time on the same day")
    if self.hour_height <= 0:
      raise ValueError("hour_height must be positive")

  @property
  def start_minutes(self) -> int:
    assert self.start_time is not None
    return self.start_time.hour * 60 + self.start_time.minute

  @property
  def end_minutes(self) -> int:
    assert self.end_time is not None
    if self.end_time == time.min and self.end_hour == 24:
      return 24 * 60
    return self.end_time.hour * 60 + self.end_time.minute

  async def draw(self, draw: Drawing, x: int, y: int, width: int, height: int) -> None:
    scale = draw.frame_scale
    days = 7 if self.show_weekend else 5
    week_start = self.week_start - timedelta(days=self.week_start.weekday())
    label_width = 52 * scale
    grid_x = x + label_width
    grid_width = max(0, width - label_width)
    col_width = grid_width / days
    header_h = min(height, self.header_height * scale)
    all_day_h = min(max(0, height - header_h), self.all_day_height * scale)
    body_y = y + header_h + all_day_h
    body_h = max(0, height - header_h - all_day_h)
    body_minutes = self.end_minutes - self.start_minutes
    pixels_per_minute = body_h / body_minutes if body_minutes else 0

    bg = self.bgcolor(self.scheme)
    fg = self.fgcolor(self.scheme)
    muted = OUTLINE_VARIANT(self.scheme)
    draw.rectangle((x, y, x + width, y + height), fill=bg)
    regular = load_font(14 * scale)
    large = load_font(24 * scale)
    event_font = load_font(13 * scale)

    # Date header and day columns.
    for day_index in range(days):
      current = week_start + timedelta(days=day_index)
      left = grid_x + round(day_index * col_width)
      right = grid_x + round((day_index + 1) * col_width)
      center = (left + right) // 2
      draw.text(
        (center, y + 9 * scale),
        current.strftime("%a").upper(),
        font=regular,
        fill=fg,
        anchor="mt",
      )
      draw.text(
        (center, y + 32 * scale), str(current.day), font=large, fill=fg, anchor="mt"
      )
      draw.line((left, y + header_h, left, y + height), fill=muted, width=max(1, scale))
    draw.line(
      (grid_x + grid_width, y + header_h, grid_x + grid_width, y + height),
      fill=muted,
      width=max(1, scale),
    )

    # Hour lines and labels.
    draw.line(
      (grid_x, body_y, grid_x + grid_width, body_y),
      fill=muted,
      width=max(1, scale),
    )
    first_hour = (self.start_minutes + 59) // 60
    for hour in range(first_hour, 25):
      minute = hour * 60
      if minute >= self.end_minutes:
        break
      yy = body_y + round((minute - self.start_minutes) * pixels_per_minute)
      draw.line((grid_x, yy, grid_x + grid_width, yy), fill=muted, width=max(1, scale))
      draw.text(
        (x + label_width - 5 * scale, yy + 3 * scale),
        f"{hour:02}:00",
        font=regular,
        fill=fg,
        anchor="rt",
      )

    draw.line(
      (grid_x, body_y + body_h, grid_x + grid_width, body_y + body_h),
      fill=muted,
      width=max(1, scale),
    )
    calendar_colors = {calendar.id: calendar.color for calendar in self.calendars}
    calendar_colors.update(self.color_overrides)
    by_day: list[list[tuple[CalendarEvent, str, datetime, datetime]]] = [
      [] for _ in range(days)
    ]
    all_day: list[tuple[CalendarEvent, str]] = []
    week_end = week_start + timedelta(days=days)
    for event in self.events:
      if event.ends_at <= event.starts_at:
        continue
      title = event.title.strip() or "Busy"
      if event.all_day:
        if event.ends_at.date() > week_start and event.starts_at.date() < week_end:
          all_day.append((event, title))
        continue
      for day_index in range(days):
        day = week_start + timedelta(days=day_index)
        day_start = datetime.combine(day, time.min, tzinfo=event.starts_at.tzinfo)
        day_end = day_start + timedelta(days=1)
        start = max(event.starts_at, day_start)
        end = min(event.ends_at, day_end)
        visible_start = day_start + timedelta(minutes=self.start_minutes)
        visible_end = day_start + timedelta(minutes=self.end_minutes)
        start, end = max(start, visible_start), min(end, visible_end)
        if end > start:
          # Give even very short events enough height for one title line.
          # Longer titles never increase the event's displayed duration.
          minimum_height = max(1, round(event_font.size * 1.22)) + 10 * scale
          minimum_duration = (
            timedelta(minutes=minimum_height / pixels_per_minute)
            if pixels_per_minute
            else timedelta()
          )
          by_day[day_index].append(
            (event, title, start, min(visible_end, max(end, start + minimum_duration)))
          )

    # Multi-day all-day spans occupy one lane each and span their covered dates.
    all_day.sort(key=lambda item: (item[0].starts_at, item[0].ends_at, item[1]))
    lanes: list[datetime] = []
    for event, title in all_day:
      start_day = max(week_start, event.starts_at.date())
      end_day = min(
        week_end,
        event.ends_at.date()
        + (timedelta(days=1) if event.ends_at.time() != time.min else timedelta()),
      )
      lane = next(
        (
          i
          for i, lane_end in enumerate(lanes)
          if lane_end <= datetime.combine(start_day, time.min)
        ),
        len(lanes),
      )
      if lane == len(lanes):
        lanes.append(datetime.combine(end_day, time.min))
      else:
        lanes[lane] = datetime.combine(end_day, time.min)
      top = y + header_h + lane * 23 * scale + 2 * scale
      bottom = min(y + header_h + all_day_h - 2 * scale, top + 20 * scale)
      if bottom <= top:
        continue
      left = grid_x + round((start_day - week_start).days * col_width) + 2 * scale
      right = grid_x + round((end_day - week_start).days * col_width) - 3 * scale
      fill = _color(
        calendar_colors.get(event.calendar_id), self.scheme.primary_container
      )
      draw.rounded_rectangle(
        (left, top, max(left, right), bottom), radius=5 * scale, fill=fill
      )
      self._draw_clipped_text(
        draw,
        title,
        left + 7 * scale,
        top + 2 * scale,
        max(0, right - left - 14 * scale),
        bottom - top - 4 * scale,
        event_font,
        _contrasting_text_color(fill, self.scheme.on_primary_container),
      )

    # Greedy interval partitioning puts concurrent events in separate columns.
    for day_index, day_events in enumerate(by_day):
      day_events.sort(key=lambda item: (item[2], item[3], item[1]))
      groups: list[list[tuple[CalendarEvent, str, datetime, datetime]]] = []
      group: list[tuple[CalendarEvent, str, datetime, datetime]] = []
      group_end: datetime | None = None
      for item in day_events:
        if group and group_end is not None and item[2] >= group_end:
          groups.append(group)
          group, group_end = [], None
        group.append(item)
        group_end = max(group_end, item[3]) if group_end else item[3]
      if group:
        groups.append(group)
      day_left = grid_x + round(day_index * col_width)
      day_right = grid_x + round((day_index + 1) * col_width)
      for cluster in groups:
        occupied_until: list[datetime] = []
        placed: list[tuple[CalendarEvent, str, datetime, datetime, int]] = []
        for event, title, start, end in cluster:
          lane = next(
            (i for i, until in enumerate(occupied_until) if until <= start),
            len(occupied_until),
          )
          if lane == len(occupied_until):
            occupied_until.append(end)
          else:
            occupied_until[lane] = end
          placed.append((event, title, start, end, lane))
        lane_count = max(1, len(occupied_until))
        gap = 2 * scale
        usable = max(1, day_right - day_left - 4 * scale - gap * (lane_count - 1))
        lane_width = usable / lane_count
        for event, title, start, end, lane in placed:
          start_minute = (
            start - datetime.combine(start.date(), time.min, tzinfo=start.tzinfo)
          ).total_seconds() / 60
          end_minute = (
            end - datetime.combine(end.date(), time.min, tzinfo=end.tzinfo)
          ).total_seconds() / 60
          top = (
            body_y
            + round((start_minute - self.start_minutes) * pixels_per_minute)
            + 1 * scale
          )
          bottom = (
            body_y
            + round((end_minute - self.start_minutes) * pixels_per_minute)
            - 1 * scale
          )
          left = day_left + 2 * scale + round(lane * (lane_width + gap))
          right = min(day_right - 2 * scale, left + round(lane_width))
          if bottom <= top or right <= left:
            continue
          fill = _color(
            calendar_colors.get(event.calendar_id), self.scheme.primary_container
          )
          draw.rounded_rectangle(
            (left, top, right, bottom), radius=5 * scale, fill=fill
          )
          text_color = _contrasting_text_color(fill, self.scheme.on_primary_container)
          text_x = left + 6 * scale
          text_y = top + 4 * scale
          text_width = right - left - 12 * scale
          text_height = bottom - top - 8 * scale
          line_height = max(1, round(event_font.size * 1.22))
          available_lines = text_height // line_height
          title_lines = self._wrapped_lines(draw, title, text_width, event_font)
          shown_title_lines = min(len(title_lines), available_lines)
          title_height = shown_title_lines * line_height
          self._draw_clipped_text(
            draw,
            title,
            text_x,
            text_y,
            text_width,
            title_height,
            event_font,
            text_color,
          )

          location = event.location.strip() if event.location else ""
          remaining_height = text_height - title_height
          if (
            location
            and shown_title_lines == len(title_lines)
            and remaining_height >= line_height
          ):
            self._draw_clipped_text(
              draw,
              location,
              text_x,
              text_y + title_height,
              text_width,
              remaining_height,
              event_font,
              text_color,
            )

    if (
      self.now is not None
      and week_start <= self.now.date() < week_end
      and self.start_minutes <= self.now.hour * 60 + self.now.minute < self.end_minutes
    ):
      day_index = (self.now.date() - week_start).days
      yy = body_y + round(
        ((self.now.hour * 60 + self.now.minute) - self.start_minutes)
        * pixels_per_minute
      )
      draw.line(
        (
          grid_x + round(day_index * col_width),
          yy,
          grid_x + round((day_index + 1) * col_width),
          yy,
        ),
        fill="#EA4335",
        width=max(2, scale),
      )

  @staticmethod
  def _draw_clipped_text(
    draw: Drawing,
    value: str,
    x: int,
    y: int,
    width: int,
    height: int,
    font: ImageFont.FreeTypeFont,
    color: str,
  ) -> None:
    if width <= 0 or height <= 0:
      return
    line_height = max(1, round(font.size * 1.22))
    max_lines = height // line_height
    if max_lines <= 0:
      return
    lines = CalendarWeek._wrapped_lines(draw, value, width, font)
    truncated = any(line.strip() for line in lines[max_lines:])
    lines = lines[:max_lines]
    if truncated and lines:
      line = lines[-1]
      while line and draw.textlength(line + "…", font=font) > width:
        line = line[:-1]
      lines[-1] = line.rstrip() + "…"
    for index, line in enumerate(lines):
      draw.text((x, y + index * line_height), line, font=font, fill=color)

  @staticmethod
  def _wrapped_lines(
    draw: Drawing, value: str, width: int, font: ImageFont.FreeTypeFont
  ) -> list[str]:
    lines: list[str] = []
    for paragraph in value.splitlines() or [""]:
      current = ""
      for word in paragraph.split():
        candidate = f"{current} {word}" if current else word
        if draw.textlength(candidate, font=font) <= width:
          current = candidate
          continue
        if current:
          lines.append(current)
          current = ""
        for character in word:
          candidate = current + character
          if current and draw.textlength(candidate, font=font) > width:
            lines.append(
              current + "-"
              if draw.textlength(current + "-", font=font) <= width
              else current
            )
            current = character
          else:
            current = candidate
      lines.append(current)
    return lines


def calendar_week_layout(
  scheme: DynamicScheme,
  week_start: date,
  events: Sequence[CalendarEvent],
  calendars: Sequence[Calendar] = (),
  color_overrides: Mapping[str, str] | None = None,
  start_time: time | None = None,
  end_time: time | None = None,
  now: datetime | None = None,
) -> CalendarWeek:
  """Create a Monday-first calendar week element."""
  return CalendarWeek(
    scheme=scheme,
    week_start=week_start,
    events=events,
    calendars=calendars,
    color_overrides=color_overrides or {},
    start_time=start_time,
    end_time=end_time,
    now=now,
  )


calendar_layout = calendar_week_layout
