import asyncio
import logging
import runpy
from logging.handlers import SocketHandler


def repl():
  logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s - %(name)-20s - %(levelname)-8s - %(message)s",
  )

  logging.getLogger("frame").setLevel(logging.WARNING)
  logging.getLogger("frame").addHandler(SocketHandler("127.0.0.1", 19996))

  from frame.flow import FLOW_CLIENT

  from .loop import LOOP

  asyncio.set_event_loop(LOOP)

  LOOP.create_task(FLOW_CLIENT.run_forever())

  # Launch Python's built-in asyncio REPL
  runpy.run_module("asyncio", run_name="__main__")
