"""Arranging browser entries as a tree, and showing one level of it a page at a time."""

import pytest

from custom_components.twincat_ads.api import BrowseEntry, build_tree, resolve_plc_type, split_path
from custom_components.twincat_ads.config_flow_handler.schemas import get_browse_schema
from custom_components.twincat_ads.config_flow_handler.schemas.options import BROWSE_PAGE_SIZE

pytestmark = pytest.mark.unit

INT = resolve_plc_type("INT")


def _entry(path: str, comment: str = "") -> BrowseEntry:
    assert INT is not None
    return BrowseEntry(path, INT, comment, read_only=False)


@pytest.mark.parametrize(
    ("path", "segments"),
    [
        pytest.param("MAIN.x", ["MAIN", "x"], id="dotted"),
        pytest.param("MAIN.arr[1,2].x", ["MAIN", "arr", "[1,2]", "x"], id="array-member"),
        pytest.param("arr[0][1]", ["arr", "[0]", "[1]"], id="nested-array"),
        pytest.param("", [], id="empty"),
    ],
)
def test_split_path(path: str, segments: list[str]) -> None:
    """Dots and array indexes separate the segments."""
    assert split_path(path) == segments


def test_build_tree() -> None:
    """Folders carry their type and comment and count the values below them; duplicates keep the first entry."""
    first = _entry("MAIN.st.a", "first")
    tree = build_tree(
        [
            first,
            _entry("MAIN.st.B"),
            _entry("main.ST.a", "duplicate"),
            _entry("MAIN.arr[0]"),
            _entry("MAIN.n"),
            _entry(""),
        ],
        {"main.st": ("ST_Thing", "A thing"), "main.arr": ("ARRAY [0..0] OF INT", "")},
    )
    assert tree.values == 4
    main = tree.find(["main"])
    assert main is not None
    assert [child.name for child in main.folders] == ["st", "arr"]
    assert [child.name for child in main.leaves] == ["n"]
    struct = tree.find(["main", "st"])
    assert struct is not None
    assert (struct.path, struct.type_name, struct.comment, struct.values) == ("MAIN.st", "ST_Thing", "A thing", 2)
    assert tree.find(["main", "st", "a"]).entry is first  # type: ignore[union-attr] - Asserted by this line.
    assert tree.find(["main", "arr", "[0]"]).path == "MAIN.arr[0]"  # type: ignore[union-attr] - Same.
    assert tree.find(["main", "missing"]) is None


def test_browse_pages() -> None:
    """A level longer than a page offers the next and previous page."""
    tree = build_tree([_entry(f"GVL.n{index}") for index in range(BROWSE_PAGE_SIZE + 5)], {})
    node = tree.find(["gvl"])
    assert node is not None

    def values(page: int) -> list[str]:
        schema = get_browse_schema(node, page, at_root=False, added={})
        return [option["value"] for option in schema.schema["node"].config["options"]]

    first = values(0)
    assert first[0] == "up"
    assert first[-1] == "page:1"
    assert len(first) == BROWSE_PAGE_SIZE + 2
    assert values(1) == [
        "up",
        "page:0",
        *(f"value:n{index}" for index in range(BROWSE_PAGE_SIZE, BROWSE_PAGE_SIZE + 5)),
    ]
