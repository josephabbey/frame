"""WiFi connectivity layout for Frame.

Displayed when wlan0 is not connected to any network. Shows the BLE
Improv Wi-Fi pairing URL as a QR code so the user can scan it with
their phone and provision the frame via Bluetooth.
"""

import logging

import aiofiles
from material_color_utilities import DynamicScheme

from frame.flow.client import FLOW_CLIENT
from frame.flow.store import FLOW_STORE
from frame.ui import (
  ON_SECONDARY_CONTAINER,
  PRIMARY,
  SECONDARY,
  SECONDARY_CONTAINER,
  SPACE_100,
  SPACE_150,
  SPACE_175,
  SPACE_200,
  SPACE_300,
  SURFACE_CONTAINER,
  Card,
  Center,
  Column,
  Element,
  QRCode,
  Row,
  Spacer,
  Text,
  TextAlign,
  TypographyRole,
)

logger = logging.getLogger(__name__)

IFACE = "wlan0"


async def wifi_connected() -> bool:
  """Return True if wlan0 has an active WPA association."""
  try:
    async with aiofiles.open("/sys/class/net/wlan0/operstate", "r") as f:
      return await f.read() == "up\n"
  except OSError:
    logger.exception("Could not read Wi-Fi state")
    return True


def wifi_layout(
  scheme: DynamicScheme,
  *,
  status_text: str = "Waiting for Wi-Fi…",
) -> Element:
  """Build a Material 3 layout guiding the user through BLE Wi-Fi setup."""

  # The /pair page on the flow server — no auth key needed for BLE pairing
  pair_url = _pair_url()

  return Row(
    scheme=scheme,
    padding=SPACE_300,
    gap=SPACE_200,
    weights=[4, 3],
    children=[
      Column(
        scheme=scheme,
        padding=SPACE_150,
        gap=SPACE_175,
        children=[
          Text(
            scheme=scheme,
            text="CONNECT TO WI-FI",
            role=TypographyRole.LABEL_MEDIUM,
            fgcolor=PRIMARY,
          ),
          Text(
            scheme=scheme,
            text="Set up your frame",
            role=TypographyRole.HEADLINE_LARGE,
            emphasized=True,
          ),
          Text(
            scheme=scheme,
            text=(
              "Scan the QR code with your phone to open Frame Setup, "
              "then follow the instructions to connect your frame to Wi-Fi "
              "over Bluetooth."
            ),
            role=TypographyRole.BODY_LARGE,
          ),
          Spacer(scheme=scheme, flex_weight=1),
          Card(
            scheme=scheme,
            bgcolor=SECONDARY_CONTAINER,
            content_padding=SPACE_150,
            children=[
              Row(
                scheme=scheme,
                gap=SPACE_100,
                children=[
                  Text(
                    scheme=scheme,
                    text="Bluetooth",
                    role=TypographyRole.TITLE_SMALL,
                    emphasized=True,
                    fgcolor=ON_SECONDARY_CONTAINER,
                  ),
                  Spacer(scheme=scheme, flex_weight=1),
                  Text(
                    scheme=scheme,
                    text=status_text,
                    role=TypographyRole.LABEL_SMALL,
                    fgcolor=SECONDARY,
                  ),
                ],
              ),
              Text(
                scheme=scheme,
                text='improv-ble is advertising "Frame"',
                role=TypographyRole.BODY_SMALL,
                fgcolor=ON_SECONDARY_CONTAINER,
              ),
            ],
          ),
        ],
      ),
      Center(
        scheme=scheme,
        child=Card(
          scheme=scheme,
          bgcolor=SURFACE_CONTAINER,
          content_padding=SPACE_200,
          children=[
            QRCode(
              scheme=scheme,
              data=pair_url,
            ),
            Text(
              scheme=scheme,
              text="Scan to set up Wi-Fi",
              role=TypographyRole.LABEL_MEDIUM,
              align=TextAlign.CENTER,
            ),
          ],
        ),
      ),
    ],
  )


def _pair_url() -> str:
  """Return the URL to the BLE pairing page on the Flow server."""
  base = FLOW_CLIENT.pairing_url
  # Strip the per-device key — the /pair page doesn't need it
  origin = base.split("/?")[0] if "/?" in base else base.rstrip("/")
  return f"{origin}/pair?key={FLOW_STORE.key}"
