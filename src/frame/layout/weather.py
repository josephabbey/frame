"""Current and weekly weather layouts composed from Frame UI elements."""

from dataclasses import dataclass
from datetime import date

from material_color_utilities import DynamicScheme

from frame.data.weather import DailyForecast, Weather, WeatherCondition
from frame.ui import (
  BACKGROUND,
  ON_SURFACE_VARIANT,
  PRIMARY,
  SHAPE_NONE,
  SPACE_25,
  SPACE_50,
  SPACE_75,
  SPACE_200,
  SPACE_300,
  Alignment,
  Card,
  Center,
  Column,
  Element,
  Icon,
  Row,
  Spacer,
  Text,
  TextAlign,
  TypographyRole,
  VerticalAlign,
)

_CONDITION_SYMBOLS: dict[WeatherCondition, str] = {
  WeatherCondition.CLEAR: "sunny",
  WeatherCondition.PARTLY_CLOUDY: "partly_cloudy_day",
  WeatherCondition.CLOUDY: "cloud",
  WeatherCondition.FOG: "foggy",
  WeatherCondition.RAIN: "rainy",
  WeatherCondition.SNOW: "weather_snowy",
  WeatherCondition.THUNDERSTORM: "thunderstorm",
  WeatherCondition.WIND: "air",
  WeatherCondition.UNKNOWN: "partly_cloudy_day",
}

_CONDITION_LABELS: dict[WeatherCondition, str] = {
  WeatherCondition.CLEAR: "Clear",
  WeatherCondition.PARTLY_CLOUDY: "Partly cloudy",
  WeatherCondition.CLOUDY: "Cloudy",
  WeatherCondition.FOG: "Fog",
  WeatherCondition.RAIN: "Rain",
  WeatherCondition.SNOW: "Snow",
  WeatherCondition.THUNDERSTORM: "Thunderstorms",
  WeatherCondition.WIND: "Windy",
  WeatherCondition.UNKNOWN: "Weather",
}


def _temperature(value: float) -> str:
  return f"{round(value):.0f}°C"


def _is_wet(condition: WeatherCondition, probability: int | None) -> bool:
  return condition in {
    WeatherCondition.RAIN,
    WeatherCondition.SNOW,
    WeatherCondition.THUNDERSTORM,
  } or (probability is not None and probability >= 30)


def _symbol(condition: WeatherCondition) -> str:
  return _CONDITION_SYMBOLS.get(condition, "partly_cloudy_day")


def _forecast_for_date(weather: Weather, target: date) -> DailyForecast | None:
  return next(
    (forecast for forecast in weather.forecast if forecast.date == target),
    weather.forecast[0] if weather.forecast else None,
  )


@dataclass(kw_only=True)
class WeatherToday(Card):
  """Current temperature, condition, and rainfall chance in a UI card."""

  weather: Weather
  today: date | None = None

  def __post_init__(self) -> None:
    self.bgcolor = BACKGROUND
    self.shape = SHAPE_NONE
    self.content_padding = SPACE_300
    current = self.weather.current
    current_date = self.today or current.observed_at.date()
    forecast = _forecast_for_date(self.weather, current_date)

    header = Column(
      scheme=self.scheme,
      gap=SPACE_25,
      main_sizes=[32, 22],
      children=[
        Text(
          scheme=self.scheme,
          text=self.weather.location.name,
          role=TypographyRole.TITLE_LARGE,
          emphasized=True,
          max_lines=1,
        ),
        Text(
          scheme=self.scheme,
          text=current_date.strftime("%A, %-d %B"),
          role=TypographyRole.BODY_MEDIUM,
          color=ON_SURFACE_VARIANT,
          max_lines=1,
        ),
      ],
    )

    current_details = [
      Text(
        scheme=self.scheme,
        text=_temperature(current.temperature_c),
        role=TypographyRole.DISPLAY_LARGE,
        size=76,
        line_height=84,
        emphasized=True,
        max_lines=1,
        valign=VerticalAlign.MIDDLE,
      ),
      Text(
        scheme=self.scheme,
        text=_CONDITION_LABELS.get(current.condition, "Weather"),
        role=TypographyRole.TITLE_MEDIUM,
        color=ON_SURFACE_VARIANT,
        max_lines=1,
      ),
    ]
    detail_sizes: list[int | None] = [88, 28]
    if forecast is not None:
      current_details.append(
        Text(
          scheme=self.scheme,
          text=f"H {_temperature(forecast.high_c)}   L {_temperature(forecast.low_c)}",
          role=TypographyRole.BODY_MEDIUM,
          color=ON_SURFACE_VARIANT,
          max_lines=1,
        )
      )
      detail_sizes.append(22)
    details = Column(
      scheme=self.scheme,
      gap=SPACE_50,
      main_sizes=detail_sizes,
      main_align=Alignment.CENTER,
      children=current_details,
    )
    symbol = Center(
      scheme=self.scheme,
      child=Icon(
        scheme=self.scheme,
        name=_symbol(current.condition),
        size=100,
        color=PRIMARY,
      ),
    )
    conditions = Row(
      scheme=self.scheme,
      gap=SPACE_200,
      weights=[3, 2],
      cross_align=Alignment.CENTER,
      children=[details, symbol],
    )

    precipitation = current.precipitation_probability
    wet_condition = forecast.condition if forecast else current.condition
    if precipitation is None and forecast is not None:
      precipitation = forecast.precipitation_probability
    content: list[Element] = [header, Spacer(scheme=self.scheme), conditions]
    sizes: list[int | None] = [56, None, 180]
    weights: list[float] = [0, 1, 0]
    if _is_wet(wet_condition, precipitation):
      label = (
        f"{precipitation}% chance of precipitation"
        if precipitation is not None
        else "Precipitation expected"
      )
      content.extend(
        [
          Spacer(scheme=self.scheme),
          Text(
            scheme=self.scheme,
            text=label,
            role=TypographyRole.BODY_MEDIUM,
            color=ON_SURFACE_VARIANT,
            max_lines=1,
          ),
        ]
      )
      sizes.extend([None, 24])
      weights.extend([1, 0])
    else:
      content.append(Spacer(scheme=self.scheme))
      sizes.append(None)
      weights.append(1)

    self.children = [
      Column(
        scheme=self.scheme,
        gap=SPACE_75,
        main_sizes=sizes,
        weights=weights,
        children=content,
      )
    ]


@dataclass(kw_only=True)
class WeatherWeek(Card):
  """Seven-day forecast laid out as seven evenly spaced UI columns."""

  weather: Weather
  today: date | None = None

  def __post_init__(self) -> None:
    self.bgcolor = BACKGROUND
    self.shape = SHAPE_NONE
    self.content_padding = SPACE_300
    target = self.today or self.weather.current.observed_at.date()
    forecasts = [item for item in self.weather.forecast if item.date >= target][:7]
    if not forecasts:
      self.children = [
        Text(
          scheme=self.scheme,
          text="No forecast available",
          role=TypographyRole.TITLE_MEDIUM,
        )
      ]
      return

    columns: list[Element] = []
    for index, forecast in enumerate(forecasts):
      day_label = "Today" if index == 0 else forecast.date.strftime("%a")
      wet = _is_wet(forecast.condition, forecast.precipitation_probability)
      precipitation: Element
      if wet:
        value = forecast.precipitation_probability
        precipitation = Text(
          scheme=self.scheme,
          text=f"{value}%" if value is not None else "Wet",
          role=TypographyRole.BODY_SMALL,
          color=ON_SURFACE_VARIANT,
          align=TextAlign.CENTER,
          max_lines=1,
        )
      else:
        precipitation = Spacer(scheme=self.scheme)
      columns.append(
        Column(
          scheme=self.scheme,
          gap=SPACE_50,
          main_sizes=[24, None, 68, None, 34, 22, 18],
          weights=[0, 1, 0, 1, 0, 0, 0],
          cross_align=Alignment.CENTER,
          children=[
            Text(
              scheme=self.scheme,
              text=day_label,
              role=TypographyRole.TITLE_SMALL,
              emphasized=True,
              align=TextAlign.CENTER,
              max_lines=1,
            ),
            Spacer(scheme=self.scheme),
            Icon(
              scheme=self.scheme,
              name=_symbol(forecast.condition),
              size=56,
              color=PRIMARY,
            ),
            Spacer(scheme=self.scheme),
            Text(
              scheme=self.scheme,
              text=_temperature(forecast.high_c),
              role=TypographyRole.TITLE_LARGE,
              emphasized=True,
              align=TextAlign.CENTER,
              max_lines=1,
            ),
            Text(
              scheme=self.scheme,
              text=f"L {_temperature(forecast.low_c)}",
              role=TypographyRole.BODY_SMALL,
              color=ON_SURFACE_VARIANT,
              align=TextAlign.CENTER,
              max_lines=1,
            ),
            precipitation,
          ],
        )
      )

    forecast_row = Row(
      scheme=self.scheme,
      gap=SPACE_50,
      cross_align=Alignment.STRETCH,
      children=columns,
    )
    self.children = [
      Column(
        scheme=self.scheme,
        gap=SPACE_75,
        main_sizes=[32, None, None],
        weights=[0, 1, 8],
        children=[
          Text(
            scheme=self.scheme,
            text=f"7-day forecast · {self.weather.location.name}",
            role=TypographyRole.TITLE_LARGE,
            emphasized=True,
            max_lines=1,
          ),
          Spacer(scheme=self.scheme),
          forecast_row,
        ],
      )
    ]


def weather_today_layout(
  scheme: DynamicScheme,
  weather: Weather,
  *,
  today: date | None = None,
) -> WeatherToday:
  return WeatherToday(scheme=scheme, weather=weather, today=today)


def weather_week_layout(
  scheme: DynamicScheme,
  weather: Weather,
  *,
  today: date | None = None,
) -> WeatherWeek:
  return WeatherWeek(scheme=scheme, weather=weather, today=today)
