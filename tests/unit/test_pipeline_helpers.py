"""Unit tests for pipeline-level helper functions and serialization correctness."""

from __future__ import annotations

import json

from autoreporter.pipeline.reviewer import _select_pages_for_review
from autoreporter.pipeline.schemas import PlannedChart, PlannedTable


def test_select_pages_all_returned_when_under_limit():
    pages = [b"page"] * 6
    result = _select_pages_for_review(pages, max_images=8)
    assert len(result) == 6
    assert [num for num, _ in result] == [1, 2, 3, 4, 5, 6]


def test_select_pages_sampled_when_over_limit():
    pages = [b"page"] * 20
    result = _select_pages_for_review(pages, max_images=8)
    nums = [num for num, _ in result]
    assert len(nums) <= 8
    # First 3 and last 2 pages always included
    assert 1 in nums
    assert 2 in nums
    assert 3 in nums
    assert 19 in nums
    assert 20 in nums
    # All indices are valid (1-based, within range)
    assert all(1 <= n <= 20 for n in nums)


def test_select_pages_no_duplicates_or_out_of_bounds():
    for total in range(9, 60):
        pages = [b"p"] * total
        result = _select_pages_for_review(pages, max_images=8)
        nums = [num for num, _ in result]
        assert len(nums) == len(set(nums)), f"Duplicates at total={total}: {nums}"
        assert len(nums) <= 8, f"Too many pages at total={total}: {len(nums)}"
        assert all(1 <= n <= total for n in nums), f"Out of bounds at total={total}: {nums}"


def test_chart_plan_items_serialize_as_valid_json():
    """Verify that model_dump() output from PlannedChart/PlannedTable produces valid JSON."""
    chart = PlannedChart(
        id="test_chart",
        output_svg="charts/test.svg",
        title="Test Chart",
        chart_type="bar",
        source_files=["data/test.csv"],
        description="A test chart",
    )
    table = PlannedTable(
        id="test_table",
        output_csv="tables/test.csv",
        caption="Test Table",
        source_files=["data/test.csv"],
        description="A test table",
    )
    plan_items = {
        "charts": [chart.model_dump()],
        "tables": [table.model_dump()],
    }
    # This must produce valid JSON (not Python repr with single quotes / True / None)
    serialized = json.dumps(plan_items, indent=2)
    roundtripped = json.loads(serialized)
    assert roundtripped["charts"][0]["id"] == "test_chart"
    assert roundtripped["tables"][0]["id"] == "test_table"
    assert roundtripped["charts"][0]["aspect_ratio"] == "16:7"
