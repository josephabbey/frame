from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from .color import Color, ColorValue
from .drawing import Drawing
from .element import Element
from .fonts import load_font
from .typography import MATERIAL_3_TYPE_SCALE, TypeStyle, TypographyRole


class TextAlign(StrEnum):
  LEFT = "left"
  CENTER = "center"
  RIGHT = "right"


class VerticalAlign(StrEnum):
  TOP = "top"
  MIDDLE = "middle"
  BOTTOM = "bottom"


@dataclass(kw_only=True)
class Text(Element):
  text: str
  role: TypographyRole = TypographyRole.BODY_LARGE
  size: int | None = None
  line_height: int | None = None
  font: str | None = None
  bold_font: str | None = None
  weight: int | None = None
  emphasized: bool = False
  letter_spacing: float | None = None
  tabular_numbers: bool = False
  type_scale: Mapping[TypographyRole, TypeStyle] | None = None
  color: Color | ColorValue | None = None
  align: TextAlign = TextAlign.LEFT
  valign: VerticalAlign = VerticalAlign.MIDDLE
  max_lines: int | None = None

  async def draw(self, draw: Drawing, x: int, y: int, width: int, height: int) -> None:
    scale = draw.frame_scale
    token = (self.type_scale or MATERIAL_3_TYPE_SCALE)[self.role]
    px_size = max(1, (self.size or token.size) * scale)
    leading = (self.line_height or token.line_height) * scale
    tracking = (
      token.tracking if self.letter_spacing is None else self.letter_spacing
    ) * scale
    weight = (
      self.weight
      if self.weight is not None
      else token.emphasized_weight
      if self.emphasized
      else token.weight
    )
    if self.emphasized and self.bold_font:
      font_path = self.bold_font
    else:
      font_path = self.font
    face = load_font(px_size, weight, path=font_path)
    line_height = max(px_size, leading)
    ascent, descent = face.getmetrics()
    half_leading = max(0, line_height - ascent - descent) // 2

    def text_width(value: str) -> float:
      return draw.textlength(value, font=face) + (len(value) - 1) * tracking

    lines: list[str] = []
    for paragraph in self.text.splitlines() or [""]:
      current = ""
      for word in paragraph.split():
        candidate = f"{current} {word}" if current else word
        if current and text_width(candidate) > width:
          lines.append(current)
          current = word
        else:
          current = candidate
      lines.append(current)
    line_limit = max(0, height // line_height)
    if self.max_lines is not None:
      line_limit = min(line_limit, self.max_lines)
    truncated = len(lines) > line_limit
    lines = lines[:line_limit]
    if truncated and lines:
      last = lines[-1].rstrip()
      while last and text_width(last + "…") > width:
        last = last[:-1]
      lines[-1] = last + "…"

    total_height = line_height * len(lines)
    if self.valign == VerticalAlign.TOP:
      top = y
    elif self.valign == VerticalAlign.MIDDLE:
      top = y + (height - total_height) // 2
    else:
      top = y + height - total_height
    if self.color is None:
      fill = self.fgcolor(self.scheme)
    elif isinstance(self.color, Color):
      fill = self.color(self.scheme)
    else:
      fill = self.color
    for index, line in enumerate(lines):
      line_width = text_width(line)
      if self.align == TextAlign.LEFT:
        left = x
      elif self.align == TextAlign.CENTER:
        left = x + (width - line_width) // 2
      else:
        left = x + width - line_width
      baseline = top + index * line_height + half_leading + ascent
      if tracking == 0:
        draw.text(
          (left, baseline),
          line,
          font=face,
          fill=fill,
          anchor="ls",
        )
        continue
      cursor = left
      for character in line:
        draw.text(
          (cursor, baseline),
          character,
          font=face,
          fill=fill,
          anchor="ls",
        )
        cursor += draw.textlength(character, font=face) + tracking
