import asyncio
import logging
from logging.handlers import SocketHandler

from inky import Inky_Impressions_7

from frame.flow import FLOW_CLIENT


def display():
  logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)-20s - %(levelname)-8s - %(message)s",
  )

  logging.getLogger("frame").setLevel(logging.DEBUG)
  logging.getLogger("frame").addHandler(SocketHandler("10.100.100.1", 19996))

  from .layout import build_layout
  from .loop import LOOP
  from .ui import render

  TODO_PERIOD = 1800
  assert TODO_PERIOD > 60  # Avoid overlapping writes

  async def refresh_loop():
    output = Inky_Impressions_7()
    output.set_border(output.WHITE)
    while True:
      layout = await build_layout()
      output.set_image(await render(layout, width=output.width, height=output.height))
      await asyncio.to_thread(output.show, busy_wait=False)
      await asyncio.sleep(TODO_PERIOD)

  LOOP.create_task(FLOW_CLIENT.run_forever())
  LOOP.create_task(refresh_loop())
  LOOP.run_forever()
