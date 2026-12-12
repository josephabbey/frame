"""Tests for FlowClient request timeouts and error handling."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from frame.flow import REQUEST_TIMEOUT, FlowClient, FlowRequestError
from frame.flow import client as flow_client_module
from frame.settings import Settings, component_set, registry


class FakeWebSocket:
  """Minimal async WebSocket fake capturing sent JSON payloads."""

  def __init__(self) -> None:
    self.sent: list[dict] = []
    self.fail_send: Exception | None = None

  async def send(self, raw: str) -> None:
    if self.fail_send is not None:
      raise self.fail_send
    self.sent.append(json.loads(raw))


def make_connected_client(
  monkeypatch: pytest.MonkeyPatch, tmp_path
) -> tuple[FlowClient, FakeWebSocket]:
  monkeypatch.setattr(
    flow_client_module,
    "IMPROV_BLE_CALLBACK_URL_FILE",
    tmp_path / ".callback-url",
  )
  client = FlowClient()
  ws = FakeWebSocket()
  client._connection = ws  # type: ignore[assignment]
  client.flow_connected.set()
  return client, ws


def test_default_request_timeout_is_three_minutes():
  assert REQUEST_TIMEOUT == 180.0


def test_send_message_request_resolves_and_rejects_errors(monkeypatch, tmp_path):
  client, ws = make_connected_client(monkeypatch, tmp_path)

  async def run() -> None:
    task = asyncio.create_task(
      client.send_message_request("web.request_json", {"url": "https://example.com"})
    )
    await asyncio.sleep(0)
    assert len(ws.sent) == 1
    req_id = ws.sent[0]["req_id"]
    await client._handle_message(
      json.dumps({"res_req_id": req_id, "status": 200, "data": {"ok": True}})
    )
    assert await task == {"res_req_id": req_id, "status": 200, "data": {"ok": True}}

    err_task = asyncio.create_task(
      client.send_json_request({"type": "web.request_json"})
    )
    await asyncio.sleep(0)
    err_req_id = ws.sent[1]["req_id"]
    await client._handle_message(
      json.dumps({"res_req_id": err_req_id, "status": 0, "error": "Upstream failed"})
    )
    with pytest.raises(FlowRequestError, match="Upstream failed") as exc_info:
      await err_task
    assert exc_info.value.payload == {
      "res_req_id": err_req_id,
      "status": 0,
      "error": "Upstream failed",
    }

  asyncio.run(run())


def test_request_timeout_does_not_clobber_concurrent_requests(monkeypatch, tmp_path):
  client, ws = make_connected_client(monkeypatch, tmp_path)

  async def run() -> None:
    slow = asyncio.create_task(client.send_message_request("slow.req", timeout=0.02))
    fast = asyncio.create_task(client.send_message_request("fast.req", timeout=1.0))
    await asyncio.sleep(0)
    slow_id = ws.sent[0]["req_id"]
    fast_id = ws.sent[1]["req_id"]
    assert slow_id != fast_id

    with pytest.raises(TimeoutError, match="slow.req"):
      await slow
    assert slow_id not in client._outstanding_reqs
    assert fast_id in client._outstanding_reqs

    await client._handle_message(json.dumps({"res_req_id": fast_id, "ok": True}))
    assert await fast == {"res_req_id": fast_id, "ok": True}

  asyncio.run(run())


def test_send_json_request_times_out_waiting_for_connection(monkeypatch, tmp_path):
  monkeypatch.setattr(
    flow_client_module,
    "IMPROV_BLE_CALLBACK_URL_FILE",
    tmp_path / ".callback-url",
  )
  client = FlowClient()

  async def run() -> None:
    with pytest.raises(TimeoutError, match="waiting for connection"):
      await client.send_message_request("ping.req", timeout=0.02)

  asyncio.run(run())


def test_disconnect_fails_outstanding_requests(monkeypatch, tmp_path):
  client, _ws = make_connected_client(monkeypatch, tmp_path)

  async def run() -> None:
    task = asyncio.create_task(client.send_message_request("test.req", timeout=5.0))
    await asyncio.sleep(0)
    assert len(client._outstanding_reqs) == 1
    client._fail_outstanding_requests(ConnectionError("Flow connection closed"))
    with pytest.raises(ConnectionError, match="Flow connection closed"):
      await task
    assert client._outstanding_reqs == {}

  asyncio.run(run())


def test_incoming_request_listener_error_and_timeout_responses(monkeypatch, tmp_path):
  client, ws = make_connected_client(monkeypatch, tmp_path)

  class EmptyError(Exception):
    pass

  def sync_fail(_msg):
    raise ValueError("bad input")

  async def async_empty_fail(_msg):
    raise EmptyError()

  async def hang(_msg):
    await asyncio.sleep(1.0)
    return {"ok": True}

  async def ok(_msg):
    return {"value": 42}

  client.register_request("sync.fail", sync_fail)
  client.register_request("async.empty", async_empty_fail)
  client.register_request("slow.handler", hang, timeout=0.02)
  client.register_request("good.handler", ok)

  async def run() -> None:
    await client._handle_message(json.dumps({"type": "sync.fail", "req_id": 10}))
    await client._handle_message(json.dumps({"type": "async.empty", "req_id": 11}))
    await client._handle_message(json.dumps({"type": "slow.handler", "req_id": 12}))
    await client._handle_message(json.dumps({"type": "good.handler", "req_id": 13}))
    await client._handle_message(json.dumps({"type": "missing.handler", "req_id": 14}))
    await asyncio.sleep(0.05)

    by_id = {item["res_req_id"]: item for item in ws.sent}
    assert by_id[10] == {"res_req_id": 10, "error": "bad input"}
    assert by_id[11] == {"res_req_id": 11, "error": "EmptyError"}
    assert by_id[12] == {
      "res_req_id": 12,
      "error": "Flow request slow.handler timed out",
    }
    assert by_id[13] == {"res_req_id": 13, "value": 42}
    assert by_id[14] == {
      "res_req_id": 14,
      "error": "Unhandled Flow message type: missing.handler",
    }

  asyncio.run(run())


@dataclass(slots=True, kw_only=True)
class DummySettings(Settings):
  count: int = 1
  override_path: Path

  @classmethod
  def path(cls):
    return cls.override_path


def test_component_set_validates_component_key_and_value(monkeypatch, tmp_path):
  dummy = DummySettings(override_path=tmp_path / "dummy_settings")
  try:
    with pytest.raises(ValueError, match="Unknown settings component"):
      component_set({"component": "Missing", "key": "count", "value": 2})

    with pytest.raises(ValueError, match="Invalid settings key"):
      component_set({"component": "DummySettings", "key": "nope", "value": 2})

    with pytest.raises(ValueError, match="Expected int value"):
      component_set({"component": "DummySettings", "key": "count", "value": None})

    component_set({"component": "DummySettings", "key": "count", "value": 5})
    assert dummy.count == 5
  finally:
    registry.pop("DummySettings", None)
