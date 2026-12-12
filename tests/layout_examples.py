"""Deterministic sample data used by layout render tests and examples."""

import asyncio
from datetime import date, datetime, time, timedelta

from material_color_utilities import theme_from_color

from frame.data.calendar import Calendar, CalendarEvent
from frame.data.tasks import Task, TaskList, TaskStatus
from frame.data.weather import (
  CurrentWeather,
  DailyForecast,
  Location,
  Weather,
  WeatherCondition,
)
from frame.layout.calendar import calendar_week_layout
from frame.layout.tasks import tasks_board_layout
from frame.layout.weather import weather_today_layout, weather_week_layout
from frame.ui import Element

WIDTH = 800
HEIGHT = 480
WEEK_START = date(2026, 12, 7)
SCHEME = theme_from_color(source="#3D5A80").schemes.light
LOCATION = Location(
  name="Portsmouth",
  latitude=50.8198,
  longitude=-1.088,
  timezone="Europe/London",
)


def _calendar_events(
  case: int,
) -> tuple[tuple[Calendar, ...], tuple[CalendarEvent, ...]]:
  calendars = (
    Calendar(id="work", name="Work", color="#FF0000"),
    Calendar(id="personal", name="Personal", color="#00FF00"),
    Calendar(id="weather", name="Weather", color="#FFFF00"),
  )
  if case == 0:
    events = (
      CalendarEvent(
        id="focus",
        calendar_id="work",
        title="Focus time",
        starts_at=datetime(2026, 12, 7, 9),
        ends_at=datetime(2026, 12, 7, 11),
        location="Home office",
      ),
      CalendarEvent(
        id="review",
        calendar_id="personal",
        title="Design review",
        starts_at=datetime(2026, 12, 7, 10),
        ends_at=datetime(2026, 12, 7, 11, 30),
        location="Studio",
      ),
      CalendarEvent(
        id="trip",
        calendar_id="work",
        title="Conference week",
        starts_at=datetime(2026, 12, 8),
        ends_at=datetime(2026, 12, 11),
        all_day=True,
      ),
      CalendarEvent(
        id="dinner",
        calendar_id="personal",
        title="Dinner with friends",
        starts_at=datetime(2026, 12, 12, 18),
        ends_at=datetime(2026, 12, 12, 20),
        location="Old Portsmouth",
      ),
    )
  elif case == 1:
    events = tuple(
      CalendarEvent(
        id=f"event-{day}-{index}",
        calendar_id=("work", "personal", "weather")[index % 3],
        title=("Planning", "A longer project check-in", "Quick call")[index % 3],
        starts_at=datetime(2026, 12, day, 8 + index, 15 if index % 2 else 0),
        ends_at=datetime(2026, 12, day, 9 + index, 0),
        location=("Meeting room", "Online", None)[index % 3],
      )
      for day in range(7, 14)
      for index in range(2)
    )
  else:
    events = (
      CalendarEvent(
        id="all-day",
        calendar_id="personal",
        title="Winter break",
        starts_at=datetime(2026, 12, 7),
        ends_at=datetime(2026, 12, 14),
        all_day=True,
      ),
      CalendarEvent(
        id="short",
        calendar_id="weather",
        title="Check in",
        starts_at=datetime(2026, 12, 9, 14),
        ends_at=datetime(2026, 12, 9, 14, 10),
      ),
      CalendarEvent(
        id="late",
        calendar_id="work",
        title="Evening deployment",
        starts_at=datetime(2026, 12, 10, 22),
        ends_at=datetime(2026, 12, 11, 1),
      ),
    )
  return calendars, events


def _task_data(case: int) -> tuple[tuple[TaskList, ...], tuple[Task, ...]]:
  if case == 0:
    lists = (
      TaskList(id="today", name="To-do"),
      TaskList(id="reminders", name="Reminders"),
    )
    tasks = (
      Task(
        id="cancel",
        list_id="today",
        title="Cancel Paramount",
        due_at=datetime(2027, 1, 3),
      ),
      Task(
        id="webinar",
        list_id="today",
        title="Watch the webinar recording and write a short summary",
      ),
      Task(
        id="groceries",
        list_id="reminders",
        title="Pick up groceries",
        due_at=datetime(2026, 12, 8),
      ),
      Task(
        id="done", list_id="today", title="Book the train", status=TaskStatus.COMPLETED
      ),
    )
  elif case == 1:
    lists = tuple(
      TaskList(id=f"list-{index}", name=name)
      for index, name in enumerate(("Next", "In progress", "Later"))
    )
    tasks = tuple(
      Task(
        id=f"task-{list_index}-{task_index}",
        list_id=f"list-{list_index}",
        title=(
          "Send project notes",
          "Review revised designs",
          "Prepare for the launch meeting",
        )[task_index % 3],
        due_at=datetime(2026, 12, 12 + task_index % 2),
        status=TaskStatus.COMPLETED if task_index == 4 else TaskStatus.NEEDS_ACTION,
      )
      for list_index in range(3)
      for task_index in range(5)
    )
  else:
    lists = (TaskList(id="home", name="Home projects"),)
    tasks = tuple(
      Task(
        id=f"home-{index}",
        list_id="home",
        title=f"Task {index + 1}: finish one part of the weekend project",
        due_at=datetime(2026, 12, 13) if index % 2 == 0 else None,
      )
      for index in range(12)
    )
  return lists, tasks


def _weather(case: int) -> Weather:
  today = WEEK_START + timedelta(days=case)
  conditions = (
    WeatherCondition.CLEAR,
    WeatherCondition.RAIN,
    WeatherCondition.PARTLY_CLOUDY,
    WeatherCondition.THUNDERSTORM,
    WeatherCondition.CLOUDY,
    WeatherCondition.SNOW,
    WeatherCondition.FOG,
  )
  forecast = tuple(
    DailyForecast(
      date=today + timedelta(days=offset),
      condition=conditions[(offset + case) % len(conditions)],
      high_c=12.0 - offset * 0.8 + case,
      low_c=6.0 - offset * 0.4 + case,
      precipitation_probability=(78 if (offset + case) % 3 == 1 else 12),
    )
    for offset in range(7)
  )
  condition = conditions[case]
  current = CurrentWeather(
    observed_at=datetime.combine(today, time(8, 30)),
    temperature_c=(8.4, 11.2, 5.8)[case],
    condition=condition,
    feels_like_c=(6.0, 9.0, 5.0)[case],
    humidity_percent=(65, 91, 72)[case],
    wind_speed_kph=(12.0, 24.0, 8.0)[case],
    precipitation_probability=(forecast[0].precipitation_probability),
  )
  return Weather(location=LOCATION, current=current, forecast=forecast)


def build_layout_examples() -> dict[str, list[Element]]:
  """Return three renderable data examples for each supported layout."""
  calendar_examples = []
  tasks_examples = []
  today_examples = []
  week_examples = []
  for case in range(3):
    calendars, events = _calendar_events(case)
    calendar_examples.append(
      calendar_week_layout(
        SCHEME,
        week_start=WEEK_START,
        events=events,
        calendars=calendars,
        start_time=time(6),
        end_time=time(23),
      )
    )
    task_lists, tasks = _task_data(case)
    tasks_examples.append(tasks_board_layout(SCHEME, task_lists, tasks))
    weather = _weather(case)
    today_examples.append(
      weather_today_layout(SCHEME, weather, today=weather.current.observed_at.date())
    )
    week_examples.append(
      weather_week_layout(SCHEME, weather, today=weather.current.observed_at.date())
    )
  return {
    "calendar": calendar_examples,
    "tasks": tasks_examples,
    "weather_today": today_examples,
    "weather_week": week_examples,
  }


def stop_imported_background_tasks() -> None:
  """Shut down the account refresh task started by the application package."""
  from frame.google.account import GOOGLE_ACCOUNT_API_TASK
  from frame.loop import LOOP

  if not GOOGLE_ACCOUNT_API_TASK.done():
    GOOGLE_ACCOUNT_API_TASK.cancel()
    try:
      LOOP.run_until_complete(GOOGLE_ACCOUNT_API_TASK)
    except asyncio.CancelledError:
      pass
  if not LOOP.is_closed():
    LOOP.close()
