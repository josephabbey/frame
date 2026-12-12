"""Google Tasks-inspired board composed from the Frame UI elements."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from material_color_utilities import DynamicScheme

from frame.data.tasks import Task, TaskList, TaskStatus
from frame.ui import (
  BACKGROUND,
  ON_SURFACE_VARIANT,
  OUTLINE_VARIANT,
  PRIMARY,
  SHAPE_NONE,
  SPACE_0,
  SPACE_25,
  SPACE_75,
  SPACE_100,
  SPACE_150,
  SURFACE_CONTAINER,
  Alignment,
  Box,
  Card,
  Column,
  Element,
  Icon,
  Row,
  Spacer,
  Text,
  TextAlign,
  TypographyRole,
  VerticalAlign,
)


def _task_row(scheme: DynamicScheme, task: Task) -> Element:
  details = [
    Text(
      scheme=scheme,
      text=task.title or "Untitled task",
      role=TypographyRole.BODY_MEDIUM,
      max_lines=2,
      valign=VerticalAlign.TOP,
    )
  ]
  sizes: list[int | None] = [None]
  weights: list[float] = [1]
  if task.due_at is not None:
    details.append(
      Text(
        scheme=scheme,
        text=task.due_at.strftime("%-d %b"),
        role=TypographyRole.LABEL_SMALL,
        color=ON_SURFACE_VARIANT,
        max_lines=1,
        valign=VerticalAlign.TOP,
      )
    )
    sizes.append(18)
    weights.append(0)
    sizes[0] = None
  return Row(
    scheme=scheme,
    gap=SPACE_100,
    main_sizes=[22, None],
    weights=[0, 1],
    cross_align=Alignment.CENTER,
    children=[
      Icon(
        scheme=scheme,
        name="radio_button_unchecked",
        size=20,
        color=PRIMARY,
      ),
      Column(
        scheme=scheme,
        gap=SPACE_25,
        main_sizes=sizes,
        weights=weights,
        children=details,
      ),
    ],
  )


def _task_list_card(
  scheme: DynamicScheme,
  task_list: TaskList,
  tasks: Sequence[Task],
  max_tasks: int,
) -> Card:
  open_tasks = [task for task in tasks if task.status == TaskStatus.NEEDS_ACTION]
  completed_count = sum(task.status == TaskStatus.COMPLETED for task in tasks)
  visible = open_tasks[:max_tasks]
  children: Sequence[Element] = [
    Text(
      scheme=scheme,
      text=task_list.name or "Tasks",
      role=TypographyRole.TITLE_LARGE,
      emphasized=True,
      max_lines=1,
    ),
    Box(scheme=scheme, bgcolor=OUTLINE_VARIANT),
    *(_task_row(scheme, task) for task in visible),
  ]
  main_sizes: list[int | None] = [30, 1, *([54] * len(visible))]
  weights: list[float] = [0] * len(children)

  if len(open_tasks) > len(visible):
    children.append(
      Text(
        scheme=scheme,
        text=f"+ {len(open_tasks) - len(visible)} more",
        role=TypographyRole.LABEL_MEDIUM,
        color=ON_SURFACE_VARIANT,
        max_lines=1,
      )
    )
    main_sizes.append(18)
    weights.append(0)

  children.append(Spacer(scheme=scheme))
  main_sizes.append(None)
  weights.append(1)
  if completed_count:
    children.append(
      Text(
        scheme=scheme,
        text=f"Completed ({completed_count})",
        role=TypographyRole.TITLE_SMALL,
        color=ON_SURFACE_VARIANT,
        max_lines=1,
      )
    )
    main_sizes.append(20)
    weights.append(0)

  return Card(
    scheme=scheme,
    bgcolor=SURFACE_CONTAINER,
    outline=PRIMARY,
    outline_width=1,
    content_padding=SPACE_150,
    children=[
      Column(
        scheme=scheme,
        gap=SPACE_75,
        main_sizes=main_sizes,
        weights=weights,
        children=children,
      )
    ],
  )


@dataclass(kw_only=True)
class TasksBoard(Card):
  """Display one UI-framework column per task list."""

  task_lists: Sequence[TaskList]
  tasks: Sequence[Task]
  now: datetime | None = None
  max_tasks_per_list: int = 6

  def __post_init__(self) -> None:
    self.bgcolor = BACKGROUND
    self.shape = SHAPE_NONE
    self.content_padding = SPACE_0
    if not self.task_lists:
      self.children = [
        Text(
          scheme=self.scheme,
          text="No task lists",
          role=TypographyRole.TITLE_LARGE,
          align=TextAlign.CENTER,
        )
      ]
      return
    columns = [
      _task_list_card(
        self.scheme,
        task_list,
        [task for task in self.tasks if task.list_id == task_list.id],
        self.max_tasks_per_list,
      )
      for task_list in self.task_lists
    ]
    self.children = [
      Row(
        scheme=self.scheme,
        gap=SPACE_150,
        weights=[1.0] * len(columns),
        children=columns,
      )
    ]


def tasks_board_layout(
  scheme: DynamicScheme,
  task_lists: Sequence[TaskList],
  tasks: Sequence[Task],
  *,
  max_tasks_per_list: int = 6,
) -> TasksBoard:
  return TasksBoard(
    scheme=scheme,
    task_lists=task_lists,
    tasks=tasks,
    max_tasks_per_list=max_tasks_per_list,
  )


tasks_layout = tasks_board_layout
