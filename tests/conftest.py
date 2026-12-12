"""Clean up application background tasks after rendering tests."""

from tests.layout_examples import stop_imported_background_tasks


def pytest_sessionfinish(session, exitstatus):
  stop_imported_background_tasks()
