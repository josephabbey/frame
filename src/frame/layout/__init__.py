"""Layout submodule for Frame."""

from .build import build_layout
from .photos import editorial, full_bleed, gallery_triptych
from .wifi import wifi_connected, wifi_layout

__all__ = [
  "build_layout",
  "editorial",
  "full_bleed",
  "gallery_triptych",
  "wifi_connected",
  "wifi_layout",
]
