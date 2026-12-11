"""Run the coverage meta tests last, after every test that records the tools it exercised."""

from __future__ import annotations


def pytest_collection_modifyitems(config, items):
    items.sort(key=lambda item: "test_coverage_meta" in item.module.__name__)
