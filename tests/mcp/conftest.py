"""Run the coverage meta tests last, after every test that records the tools it exercised."""

from __future__ import annotations


def pytest_collection_modifyitems(config, items):
    items.sort(key=lambda item: item.module.__name__.endswith("test_coverage_meta"))
