"""The browser's values arranged as a tree: programs and lists, then structs and arrays, then the values."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import re

from .symbols import BrowseEntry

_SEGMENT_RE = re.compile(r"\[[^\]]*\]|[^.\[]+")


def split_path(path: str) -> list[str]:
    """
    Split `MAIN.arr[1,2].x` into `MAIN`, `arr`, `[1,2]` and `x`.

    Returns:
        The path's segments.

    """
    return _SEGMENT_RE.findall(path)


@dataclass(slots=True)
class BrowseNode:
    """A folder (program, list, struct, array) or a value; the root has an empty path."""

    name: str
    path: str
    type_name: str = ""
    comment: str = ""
    entry: BrowseEntry | None = None
    children: dict[str, BrowseNode] = field(default_factory=dict)
    values: int = 0

    @property
    def folders(self) -> list[BrowseNode]:
        """Children that contain values, in declaration order."""
        return [child for child in self.children.values() if child.children]

    @property
    def leaves(self) -> list[BrowseNode]:
        """Children that are values, in declaration order."""
        return [child for child in self.children.values() if child.entry is not None]

    def find(self, keys: Iterable[str]) -> BrowseNode | None:
        """
        Follow lower-case child keys down from this node.

        Returns:
            The node, or None when a key does not exist.

        """
        node: BrowseNode | None = self
        for key in keys:
            node = node.children.get(key) if node is not None else None
        return node


def build_tree(entries: Iterable[BrowseEntry], folders: Mapping[str, tuple[str, str]]) -> BrowseNode:
    """
    Arrange entries by their path; where two entries share a path (ignoring case), the first one wins.

    Returns:
        The root node.

    """
    root = BrowseNode("", "")
    for entry in entries:
        segments = split_path(entry.path)
        if not segments:
            continue
        nodes = [root]
        node = root
        for index, segment in enumerate(segments):
            key = segment.lower()
            child = node.children.get(key)
            if child is None:
                path = "".join(
                    part if part.startswith("[") or position == 0 else f".{part}"
                    for position, part in enumerate(segments[: index + 1])
                )
                type_name, comment = folders.get(path.lower(), ("", ""))
                child = node.children[key] = BrowseNode(segment, path, type_name, comment)
            node = child
            nodes.append(node)
        if node.entry is not None:
            continue
        node.entry = entry
        for parent in nodes[:-1]:
            parent.values += 1
    return root


__all__ = ["BrowseNode", "build_tree", "split_path"]
