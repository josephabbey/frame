"""Shared font discovery and variable-font helpers for UI elements."""

from pathlib import Path
from typing import cast

from PIL import ImageFont

MATERIAL_SYMBOLS_FONT = Path(
  "/usr/share/fonts/ttf-material-symbols-variable/"
  "MaterialSymbolsRounded[FILL,GRAD,opsz,wght].ttf"
)


def font_candidates(weight: int = 400) -> list[Path]:
  face = "Bold" if weight >= 600 else "Medium" if weight >= 500 else "Regular"
  roots = [
    Path.home() / ".fonts",
    Path.home() / ".local/share/fonts",
    Path("/usr/share/fonts/truetype/roboto"),
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/share/fonts/dejavu"),
    Path("/usr/share/fonts/noto"),
  ]
  candidates = [root / f"Roboto-{face}.ttf" for root in roots]
  candidates.extend(
    root / ("DejaVuSans-Bold.ttf" if weight >= 600 else "DejaVuSans.ttf")
    for root in roots
  )
  return candidates


def load_font(
  size: int,
  weight: int = 400,
  *,
  path: str | Path | None = None,
) -> ImageFont.FreeTypeFont:
  """Load a font at pixel size, falling back to system sans-serif fonts."""
  candidates = (
    [Path(path).expanduser()] if path is not None else font_candidates(weight)
  )
  for candidate in candidates:
    try:
      font = ImageFont.truetype(
        str(candidate), max(1, size), layout_engine=ImageFont.Layout.RAQM
      )
      if path is not None:
        set_variable_axes(font, {"wght": weight})
      return font
    except OSError:
      continue
  return cast(ImageFont.FreeTypeFont, ImageFont.load_default(size=max(1, size)))


def set_variable_axes(font: ImageFont.FreeTypeFont, values: dict[str, float]) -> None:
  """Set named axes supported by a variable font; ignore absent axes."""
  get_axes = getattr(font, "get_variation_axes", None)
  set_axes = getattr(font, "set_variation_by_axes", None)
  if get_axes is None or set_axes is None:
    return
  try:
    axes = get_axes()
    axis_values = [axis["default"] for axis in axes]
    aliases = {
      "wght": {"wght", "weight"},
      "weight": {"weight", "wght"},
      "opsz": {"opsz", "optical size"},
      "optical size": {"optical size", "opsz"},
    }
    for index, axis in enumerate(axes):
      name = axis["name"]
      if isinstance(name, bytes):
        name = name.decode(errors="ignore")
      key = str(name).lower()
      requested = next(
        (
          value
          for axis_name, value in values.items()
          if key in aliases.get(axis_name.lower(), {axis_name.lower()})
        ),
        None,
      )
      if requested is not None:
        axis_values[index] = min(axis["maximum"], max(axis["minimum"], requested))
    set_axes(axis_values)
  except OSError, TypeError, ValueError, KeyError:
    return
