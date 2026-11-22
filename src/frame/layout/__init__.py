"""Layout submodule for Frame."""

from .build import build_layout
from .pairing import pairing_layout
from .photos import editorial, full_bleed, gallery_triptych
from .wifi import wifi_connected, wifi_layout

__all__ = [
  "build_layout",
  "editorial",
  "full_bleed",
  "gallery_triptych",
  "pairing_layout",
  "wifi_connected",
  "wifi_layout",
]
