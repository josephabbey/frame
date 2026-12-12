"""Icon element backed by Material Symbols font ligatures."""

from dataclasses import dataclass

from .color import Color, ColorValue
from .drawing import Drawing
from .element import Element
from .fonts import MATERIAL_SYMBOLS_FONT, load_font, set_variable_axes


@dataclass(kw_only=True)
class Icon(Element):
  """Draw a Material Symbols ligature, such as ``sunny`` or ``check``."""

  name: str
  size: int = 24
  color: Color | ColorValue | None = None
  filled: bool = False
  weight: int = 400
  font_path: str | None = None

  async def draw(self, draw: Drawing, x: int, y: int, width: int, height: int) -> None:
    if width <= 0 or height <= 0:
      return
    scale = draw.frame_scale
    pixel_size = max(1, self.size * scale)
    path = self.font_path or str(MATERIAL_SYMBOLS_FONT)
    font = load_font(pixel_size, self.weight, path=path)
    set_variable_axes(
      font,
      {
        "FILL": 1 if self.filled else 0,
        "opsz": pixel_size,
        "wght": self.weight,
      },
    )
    if self.color is None:
      fill = self.fgcolor(self.scheme)
    elif isinstance(self.color, Color):
      fill = self.color(self.scheme)
    else:
      fill = self.color
    draw.text(
      (x + width // 2, y + height // 2),
      self.name,
      font=font,
      fill=fill,
      anchor="mm",
    )
