"""Google Tasks implementation of :class:`frame.data.TasksAPI`."""

import asyncio
from collections.abc import Sequence
from datetime import datetime

from frame.cache import DATA_CACHE
from frame.cache.data import provider_cache_key
from frame.data.tasks import Task, TaskList, TaskPriority, TasksAPI, TaskStatus

from .account import ALL_SCOPES
from .client import GOOGLE_CLIENT

BASE_URL = "https://tasks.googleapis.com/tasks/v1"
SCOPES = {"https://www.googleapis.com/auth/tasks.readonly"}
ALL_SCOPES.update(SCOPES)


def _timestamp(value: str | None) -> datetime | None:
  return datetime.fromisoformat(value) if value else None


class GoogleTasksAPI(TasksAPI):
  @DATA_CACHE.cached(
    key=lambda self: provider_cache_key("google.tasks", "list_task_lists"),
    ttl=1800.0,
    stale_ttl=86400.0,
    refresh_timeout=35.0,
  )
  async def list_task_lists(self) -> Sequence[TaskList]:
    payload = await GOOGLE_CLIENT.request_json("GET", f"{BASE_URL}/users/@me/lists")
    return tuple(
      TaskList(id=str(item["id"]), name=str(item.get("title", "")))
      for item in payload.get("items", [])
    )

  @DATA_CACHE.cached(
    key=lambda self, *, list_ids=None, include_completed=False: provider_cache_key(
      "google.tasks",
      "list_tasks",
      list_ids=sorted(list_ids) if list_ids is not None else None,
      include_completed=include_completed,
    ),
    ttl=300.0,
    stale_ttl=86400.0,
    refresh_timeout=35.0,
  )
  async def list_tasks(
    self,
    *,
    list_ids: Sequence[str] | None = None,
    include_completed: bool = False,
  ) -> Sequence[Task]:
    ids = list_ids or tuple(item.id for item in await self.list_task_lists())

    async def fetch(list_id: str) -> tuple[Task, ...]:
      payload = await GOOGLE_CLIENT.request_json(
        "GET",
        f"{BASE_URL}/lists/{list_id}/tasks",
        params={"showCompleted": str(include_completed).lower()},
      )
      return tuple(
        Task(
          id=str(item["id"]),
          list_id=list_id,
          title=str(item.get("title", "")),
          status=TaskStatus(
            item.get("status", "needsAction").replace("needsAction", "needs_action")
          ),
          due_at=_timestamp(item.get("due")),
          completed_at=_timestamp(item.get("completed")),
          priority=TaskPriority.MEDIUM,
          notes=item.get("notes"),
          url=item.get("webViewLink"),
        )
        for item in payload.get("items", [])
      )

    tasks: list[Task] = []
    for fetched in await asyncio.gather(*(fetch(list_id) for list_id in ids)):
      tasks.extend(fetched)
    return tuple(tasks)


GOOGLE_TASKS_API = GoogleTasksAPI()
