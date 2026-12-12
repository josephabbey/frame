"""Render smoke tests for the calendar, task, and weather layouts."""

import asyncio

import pytest

from frame.ui import render
from tests.layout_examples import HEIGHT, WIDTH, build_layout_examples

EXAMPLES = build_layout_examples()
CASES = [
  (layout_name, case_index, layout)
  for layout_name, layouts in EXAMPLES.items()
  for case_index, layout in enumerate(layouts, start=1)
]


@pytest.mark.parametrize(
  ("layout_name", "case_index", "layout"),
  CASES,
  ids=[f"{name}-{index}" for name, index, _ in CASES],
)
def test_layout_renders_with_sample_data(layout_name, case_index, layout):
  image = asyncio.run(render(layout, WIDTH, HEIGHT))

  assert image.size == (WIDTH, HEIGHT), f"{layout_name} example {case_index}"
  colors = image.getcolors(maxcolors=WIDTH * HEIGHT)
  assert colors is not None and len(colors) > 1


def test_renderer_can_return_pre_eink_rgb_image():
  layout = EXAMPLES["weather_today"][1]
  image = asyncio.run(render(layout, WIDTH, HEIGHT, apply_pallete=False))

  colors = image.getcolors(maxcolors=WIDTH * HEIGHT)
  assert colors is not None and len(colors) > 7
