"""Generate three PNG examples for each calendar, tasks, and weather layout.

Run with:
    uv run python tests/render_layout_examples.py
"""

import argparse
import asyncio
from pathlib import Path

from layout_examples import (
  HEIGHT,
  WIDTH,
  build_layout_examples,
  stop_imported_background_tasks,
)

from frame.ui import render


async def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
    "--output",
    type=Path,
    default=Path("tests/rendered_layout_examples"),
    help="directory for generated PNG images",
  )
  args = parser.parse_args()
  args.output.mkdir(parents=True, exist_ok=True)
  for layout_name, examples in build_layout_examples().items():
    for case_index, layout in enumerate(examples, start=1):
      for label, apply_pallete in (("full-color", False), ("rendered", True)):
        image = await render(layout, WIDTH, HEIGHT, apply_pallete=apply_pallete)
        output_path = args.output / f"{layout_name}-{case_index}-{label}.png"
        image.save(output_path)
        print(f"Wrote {output_path}")


if __name__ == "__main__":
  try:
    asyncio.run(main())
  finally:
    stop_imported_background_tasks()
