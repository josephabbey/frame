import asyncio
import inspect
import json
import logging
import os
import random
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any, cast

import websockets
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from .store import FLOW_STORE

logger = logging.getLogger(__name__)

FLOW_DOMAIN = (
  (cast(str, os.environ.get("FRAME_FLOW_DOMAIN")))
  if ("FRAME_FLOW_DOMAIN" in os.environ)
  else "localhost:3000"
)

FLOW_SECURE = os.environ.get("FRAME_FLOW_SECURE") == "1"

RECONNECT_DELAY = 2.0  # seconds
MAX_RECONNECT_DELAY = 60.0  # seconds
BACKOFF_FACTOR = 1.5

# How long to wait for a Flow request/response round-trip before giving up.
REQUEST_TIMEOUT = 180.0  # seconds (3 minutes)

FlowListener = Callable[[Mapping], Any | Coroutine[Any, Any, Any]]
FlowRequestListener = Callable[
  [Mapping], Mapping[str, Any] | None | Coroutine[Any, Any, Mapping[str, Any] | None]
]


class FlowRequestError(RuntimeError):
  """Raised when a Flow request fails on the remote peer or relay."""

  def __init__(
    self,
    message: str,
    *,
    payload: Mapping[str, Any] | None = None,
  ) -> None:
    super().__init__(message)
    self.payload = payload


def _extract_error_message(payload: Mapping[str, Any]) -> str:
  error = payload.get("error")
  if isinstance(error, Mapping):
    error = error.get("message")
  if isinstance(error, str):
    return error.strip() or "Flow request failed"
  return str(error) if error is not None else "Flow request failed"


IMPROV_BLE_CALLBACK_URL_FILE = Path.home() / ".callback-url"


class FlowClient:
  phone_connected: asyncio.Event
  flow_connected: asyncio.Event
  _connection: ClientConnection | None
  _registered_listeners: dict[str, FlowListener]
  _registered_request_listeners: dict[str, FlowRequestListener]
  _request_timeouts: dict[str, float | None]
  _outstanding_reqs: dict[int | str, asyncio.Future[Mapping[str, Any]]]

  def __init__(self) -> None:
    self.phone_connected = asyncio.Event()
    self.flow_connected = asyncio.Event()
    self._connection = None
    self._req_id = 0

    self._registered_listeners = {}
    self._registered_request_listeners = {}
    self._request_timeouts = {}
    self._outstanding_reqs = {}

    logger.debug(f"Pairing URL: {FLOW_STORE.key}")

    try:
      with open(IMPROV_BLE_CALLBACK_URL_FILE, "w") as f:
        f.write(self.pairing_url)
    except Exception:
      logger.warning("Failed to write improv_ble redirect url", exc_info=True)

  @property
  def websocket_url(self) -> str:
    """The active WebSocket URL for this frame."""
    return f"ws{'s' if FLOW_SECURE else ''}://{FLOW_DOMAIN}/api/socket?role=device&key={FLOW_STORE.key}"

  @property
  def pairing_url(self) -> str:
    return f"http{'s' if FLOW_SECURE else ''}://{FLOW_DOMAIN}/?key={FLOW_STORE.key}"

  def register(self, msg_type: str, callback: FlowListener) -> Callable[[], None]:
    self._registered_listeners[msg_type] = callback
    logger.info(f"New flow registered: {msg_type}")

    def unregister() -> None:
      self._registered_listeners.pop(msg_type, None)

    return unregister

  def register_request(
    self,
    msg_type: str,
    callback: FlowRequestListener,
    timeout: float | None = REQUEST_TIMEOUT,
  ) -> Callable[[], None]:
    if timeout is not None and timeout < 0:
      raise ValueError("timeout must be non-negative")
    self._registered_request_listeners[msg_type] = callback
    self._request_timeouts[msg_type] = timeout
    logger.info(f"New flow request registered: {msg_type}")

    def unregister() -> None:
      self._registered_request_listeners.pop(msg_type, None)
      self._request_timeouts.pop(msg_type, None)

    return unregister

  # Lifecycle management

  async def run_forever(self) -> None:
    """Maintain connection with exponential backoff and jitter."""
    current_delay = RECONNECT_DELAY
    while True:
      try:
        await self.connect()
        current_delay = RECONNECT_DELAY
      except asyncio.CancelledError:
        break

      jitter = random.uniform(0.8, 1.2)
      sleep_time = min(current_delay * jitter, MAX_RECONNECT_DELAY)
      current_delay = min(current_delay * BACKOFF_FACTOR, MAX_RECONNECT_DELAY)
      try:
        await asyncio.sleep(sleep_time)
      except asyncio.CancelledError:
        break

  def _fail_outstanding_requests(self, exc: BaseException) -> None:
    for req_id, future in list(self._outstanding_reqs.items()):
      self._outstanding_reqs.pop(req_id, None)
      if not future.done():
        future.set_exception(exc)

  async def connect(self) -> None:
    """Connect to the WebSocket and process incoming messages."""
    try:
      logger.info("Flow Connecting")
      async with websockets.connect(self.websocket_url) as ws:
        self._connection = ws
        self.flow_connected.set()
        logger.info("Flow Connected: %s", self.websocket_url)

        async for raw in ws:
          await self._handle_message(raw)
    except (
      TimeoutError,
      ConnectionClosed,
      OSError,
    ) as exc:
      logger.warning("Flow connection lost: %s", exc)
    except asyncio.CancelledError:
      raise
    except Exception:
      logger.exception("Unexpected error in Flow client")
    finally:
      logger.info("Flow Disconnected")
      self.phone_connected.clear()
      self.flow_connected.clear()
      self._connection = None
      self._fail_outstanding_requests(ConnectionError("Flow connection closed"))

  async def send_json_now(self, payload: Mapping[str, Any]) -> None:
    """Send a JSON payload over the active WebSocket."""
    if self._connection is None or not self.flow_connected.is_set():
      raise ConnectionError("WebSocket is not connected")
    await self._connection.send(json.dumps(payload))

  async def send_json(self, payload: Mapping[str, Any]) -> None:
    await self.flow_connected.wait()
    await self.send_json_now(payload)

  async def send_message(
    self, message_type: str, fields: Mapping[str, Any] | None = None
  ) -> None:
    return await self.send_json({"type": message_type, **(fields or {})})

  async def send_json_request_now(
    self,
    payload: Mapping[str, Any],
    timeout: float | None = REQUEST_TIMEOUT,
  ) -> Mapping[str, Any]:
    """Send a JSON payload over the active WebSocket and await a response."""
    if timeout is not None and timeout < 0:
      raise ValueError("timeout must be non-negative")
    if self._connection is None or not self.flow_connected.is_set():
      raise ConnectionError("WebSocket is not connected")
    p = dict(payload)
    self._req_id += 1
    req_id = self._req_id
    p["req_id"] = req_id
    future: asyncio.Future[Mapping[str, Any]] = (
      asyncio.get_running_loop().create_future()
    )
    self._outstanding_reqs[req_id] = future
    try:
      await self._connection.send(json.dumps(p))
      return await asyncio.wait_for(future, timeout=timeout)
    except TimeoutError:
      raise TimeoutError(
        f"Flow request {p.get('type')} (req_id {req_id}) timed out"
      ) from None
    finally:
      self._outstanding_reqs.pop(req_id, None)

  async def send_json_request(
    self,
    payload: Mapping[str, Any],
    timeout: float | None = REQUEST_TIMEOUT,
  ) -> Mapping[str, Any]:
    if timeout is not None and timeout < 0:
      raise ValueError("timeout must be non-negative")
    if timeout is None:
      await self.flow_connected.wait()
      return await self.send_json_request_now(payload, timeout=None)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    try:
      await asyncio.wait_for(self.flow_connected.wait(), timeout=timeout)
    except TimeoutError:
      raise TimeoutError(
        f"Flow request {payload.get('type')} timed out waiting for connection"
      ) from None
    remaining = max(0.0, deadline - loop.time())
    return await self.send_json_request_now(payload, timeout=remaining)

  async def send_message_request(
    self,
    message_type: str,
    fields: Mapping[str, Any] | None = None,
    timeout: float | None = REQUEST_TIMEOUT,
  ) -> Mapping[str, Any]:
    return await self.send_json_request(
      {"type": message_type, **(fields or {})},
      timeout=timeout,
    )

  async def _handle_message(self, raw: str | bytes) -> None:
    try:
      payload = json.loads(raw)
      if not isinstance(payload, dict):
        return
    except (ValueError, TypeError, UnicodeError) as exc:
      logger.warning("Received invalid JSON from Flow relay: %r (%s)", raw, exc)
      return

    logger.debug(f"Message: {payload}")

    res_req_id = payload.get("res_req_id")
    if (
      res_req_id is not None
      and not isinstance(res_req_id, bool)
      and isinstance(res_req_id, (int, str))
    ):
      req = self._outstanding_reqs.pop(res_req_id, None)
      if req is not None and not req.done():
        if payload.get("error") is not None:
          req.set_exception(
            FlowRequestError(_extract_error_message(payload), payload=payload)
          )
        else:
          req.set_result(payload)
      return

    msg_type = payload.get("type")

    if not isinstance(msg_type, str):
      logger.warning("Invalid Flow message type")
      return

    if msg_type == "phone_connected":
      logger.info("Phone Connected")
      self.phone_connected.set()
      asyncio.create_task(self.send_message("device_already_connected"))
      if not FLOW_STORE.phone_has_connected:
        FLOW_STORE.phone_has_connected = True
      return

    if msg_type == "phone_already_connected":
      logger.info("Phone Connected")
      self.phone_connected.set()
      if not FLOW_STORE.phone_has_connected:
        FLOW_STORE.phone_has_connected = True
      return

    if msg_type == "phone_disconnected":
      logger.info("Phone Disconnected")
      self.phone_connected.clear()
      return

    if msg_type in self._registered_listeners:
      callback = self._registered_listeners[msg_type]
      try:
        awaitable = callback(payload)
      except Exception:
        logger.exception("Flow listener %s raised", msg_type)
        return
      if inspect.isawaitable(awaitable):
        asyncio.create_task(self._run_listener(msg_type, awaitable))
    elif msg_type in self._registered_request_listeners:
      callback = self._registered_request_listeners[msg_type]
      timeout = self._request_timeouts.get(msg_type, REQUEST_TIMEOUT)
      asyncio.create_task(
        self._respond(payload.get("req_id"), msg_type, callback, payload, timeout)
      )
    else:
      logger.warning(f"Unhandled Flow message type: {msg_type}")
      req_id = payload.get("req_id")
      if (
        req_id is not None
        and not isinstance(req_id, bool)
        and isinstance(req_id, (int, str))
      ):
        asyncio.create_task(
          self._send_response(
            req_id, {"error": f"Unhandled Flow message type: {msg_type}"}
          )
        )

  async def _run_listener(self, msg_type: str, awaitable: Any) -> None:
    try:
      await awaitable
    except asyncio.CancelledError:
      raise
    except Exception:
      logger.exception("Flow listener %s failed", msg_type)

  async def _send_response(self, req_id: int | str, body: Mapping[str, Any]) -> None:
    if self._connection is None or not self.flow_connected.is_set():
      return
    try:
      await self.send_json_now({**body, "res_req_id": req_id})
    except Exception:
      logger.exception("Failed to send Flow response for req_id %s", req_id)

  async def _respond(
    self,
    req_id: Any,
    msg_type: str,
    callback: FlowRequestListener,
    payload: Mapping[str, Any],
    timeout: float | None,
  ) -> None:
    """Execute a Flow request listener and send its response or error."""
    error: str | None = None
    result: Mapping[str, Any] | None = None
    try:
      maybe_awaitable = callback(payload)
      if inspect.isawaitable(maybe_awaitable):
        result = await asyncio.wait_for(maybe_awaitable, timeout=timeout)
      else:
        result = maybe_awaitable
      if result is not None and not isinstance(result, Mapping):
        raise TypeError(
          f"Flow request listener {msg_type} returned invalid response type: "
          f"{type(result).__name__}"
        )
    except asyncio.CancelledError:
      raise
    except TimeoutError:
      logger.warning("Flow request listener %s timed out after %ss", msg_type, timeout)
      error = f"Flow request {msg_type} timed out"
    except Exception as exc:
      logger.exception("Flow request listener %s failed", msg_type)
      error = str(exc).strip() or type(exc).__name__

    if req_id is None or isinstance(req_id, bool) or not isinstance(req_id, (int, str)):
      if req_id is not None:
        logger.warning("Ignoring invalid req_id %r for %s", req_id, msg_type)
      return

    if error is not None:
      await self._send_response(req_id, {"error": error})
    elif result is None:
      await self._send_response(req_id, {})
    else:
      await self._send_response(req_id, result)


FLOW_CLIENT = FlowClient()

# NOTE: callers (display/debug/repl) must schedule FLOW_CLIENT.run_forever() on
# the running loop; creating the task at import time would be destroyed before
# the loop ever runs.
