"""Extract notation fences while retaining their source coordinates."""

import re
import shlex
from dataclasses import dataclass, field

NOTATIONS = {"ephn", "ivun"}
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
QUOTE = re.compile(r" {0,3}>[ \t]?")
LIST_ITEM = re.compile(r" {0,3}(?:[-+*]|[0-9]{1,9}[.)]) {1,4}")
COMMENT = re.compile(r" {0,3}<!--")


@dataclass
class Fence:
    marker: str
    notation: str | None
    start: int
    lines: list[str] = field(default_factory=list)


def fence_notation(info):
    info = info.strip()
    if info.startswith("{") and info.endswith("}"):
        try:
            attributes = shlex.split(info[1:-1])
        except ValueError:
            return None
        return next((word[1:] for word in attributes
                     if word.startswith(".") and word[1:] in NOTATIONS), None)
    words = info.split(maxsplit=1)
    return words[0] if words and words[0] in NOTATIONS else None


def match_containers(line, containers):
    offset = 0
    for index, indent in enumerate(containers):
        if indent is None:
            quote = QUOTE.match(line, offset)
            if quote is None:
                return offset, index
            offset = quote.end()
        elif line.startswith(" " * indent, offset):
            offset += indent
        elif not line[offset:].strip(" \t"):
            offset = len(line)
        else:
            return offset, index
    return offset, len(containers)


def open_containers(line, offset, containers):
    while True:
        quote = QUOTE.match(line, offset)
        item = LIST_ITEM.match(line, offset) if quote is None else None
        if quote is not None:
            containers.append(None)
            offset = quote.end()
        elif item is not None:
            containers.append(item.end() - offset)
            offset = item.end()
        else:
            return offset


def blocks(source, language):
    if language in NOTATIONS:
        yield language, 0, source
    elif language == "glyph":
        fences = list(fenced_blocks(source))
        yield from fences or [(language, 0, source)]
    elif language in {"markdown", "pandoc"}:
        yield from fenced_blocks(source)


def fenced_blocks(source):
    fence = None
    in_comment = False
    containers = []
    start = 0
    for line in source.split("\n"):
        end = min(start + len(line) + 1, len(source))
        prefix, matched = match_containers(line, containers)
        if matched < len(containers):
            if fence and fence.notation:
                yield fence.notation, fence.start, "".join(fence.lines)
            fence = None
            in_comment = False
            del containers[matched:]

        if fence is not None:
            closing = FENCE.fullmatch(line, prefix)
            if (closing and closing[1].startswith(fence.marker)
                    and not closing[2].strip(" \t")):
                if fence.notation:
                    yield fence.notation, fence.start, "".join(fence.lines)
                fence = None
            elif fence.notation:
                # Container markers are ASCII. Masking them preserves byte
                # columns, UTF-16 columns, and newlines for diagnostics.
                fence.lines.append(" " * prefix + source[start + prefix:end])
        else:
            if not in_comment:
                prefix = open_containers(line, prefix, containers)
                in_comment = COMMENT.match(line, prefix) is not None
            if in_comment:
                in_comment = line.find("-->", prefix) < 0
            else:
                opening = FENCE.fullmatch(line, prefix)
                if opening and (opening[1][0] != "`" or "`" not in opening[2]):
                    fence = Fence(opening[1], fence_notation(opening[2]), end)
        start = end

    if fence and fence.notation:
        yield fence.notation, fence.start, "".join(fence.lines)
