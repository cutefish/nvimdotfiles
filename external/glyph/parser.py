"""Parse specification notations into source spans for glyph."""

import re
from bisect import bisect_right
from dataclasses import dataclass

NOTATIONS = {"ephn", "ivun"}
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9$]*")
LABEL_WORD = r"[A-Za-z_][A-Za-z_0-9$.:#']*"
LABEL = re.compile(rf"{LABEL_WORD}(?:[ \t]+{LABEL_WORD})+")
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9$.:#' \t]*")
TAG_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(?=:)")
BINDING_NAME = re.compile(r"[ \t\n]*([A-Za-z_][A-Za-z_0-9$]*)[ \t\n]*:")
COMMENT = re.compile(r"[ \t]*//[^\n]*")
BLANK = re.compile(r"[ \t]*\n")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})([^\n]*)")
OPERATORS = ("->", "...", "{", "|", "}", "=")


@dataclass
class Token:
    kind: str
    start: int
    end: int
    message: str = ""


@dataclass
class Symbol:
    token: Token
    name: str
    notation: str
    owner: str | None
    definition: bool


def blocks(source, language):
    if language in NOTATIONS:
        yield language, 0, len(source)
        return

    # Track ordinary fences too, including ones containing shorter fences.
    fence = None
    offset = 0
    for line in source.split("\n"):
        match = FENCE.fullmatch(line)
        if fence is None and match:
            marker, info = match.groups()
            if marker[0] != "`" or "`" not in info:
                words = info.strip().split()
                language = words[0] if words else ""
                fence = marker, language, offset + len(line) + 1
        elif fence is not None and match:
            marker, language, start = fence
            closing, tail = match.groups()
            if closing.startswith(marker) and not tail.strip(" \t"):
                if language in NOTATIONS:
                    yield language, start, offset
                fence = None
        offset += len(line) + 1
    if fence is not None:
        _, language, start = fence
        if language in NOTATIONS:
            yield language, min(start, len(source)), len(source)


def balanced(text, start, opener, closer):
    depth = 1
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if not depth:
                return index + 1
        index += 1
    return None


def tokenize(text):
    index = 0
    while index < len(text):
        if index == 0 or text[index - 1] == "\n":
            match = COMMENT.match(text, index)
            if match:
                yield Token("comment", index, match.end())
                index = match.end() + 1
                continue
            match = BLANK.match(text, index)
            if match:
                yield Token("blank", index, match.end())
                index = match.end()
                continue

        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char in "([":
            kind, closer = ("tag", "]") if char == "[" else ("arguments", ")")
            end = balanced(text, index, char, closer)
            if end is None:
                yield Token("error", index, index + 1, f"Expected '{closer}'")
                break
            yield Token(kind, index, end)
            index = end
            continue

        match = NAME.match(text, index)
        if match:
            name = match.group().rstrip(" \t")
            end = index + len(name)
            if text[match.end():match.end() + 1] == "(":
                yield Token("method", index, end)
            elif IDENTIFIER.fullmatch(name):
                yield Token("identifier", index, end)
            elif LABEL.fullmatch(name):
                yield Token("location", index, end)
            else:
                message = "Expected a method or location"
                yield Token("error", index, end, message)
            index = match.end()
            continue

        for operator in OPERATORS:
            if text.startswith(operator, index):
                yield Token(operator, index, index + len(operator))
                index += len(operator)
                break
        else:
            yield Token("error", index, index + 1, "Unexpected character")
            index += 1

    yield Token("eof", len(text), len(text))


class SyntaxIssue(Exception):
    def __init__(self, token, message):
        self.token = token
        self.message = token.message or message


class Block:
    def __init__(self, source, notation, start, end):
        self.source = source
        self.notation = notation
        self.highlights = []
        self.diagnostics = []
        self.symbols = []
        self.tokens = []
        self.index = 0
        self.owner = None

        for token in tokenize(source[start:end]):
            token.start += start
            token.end += start
            if token.kind == "comment":
                self.highlight(token, "comment")
            else:
                self.tokens.append(token)

    def highlight(self, token, style, modifiers=0):
        self.highlights.append((token.start, token.end, style, modifiers))

    def peek(self):
        return self.tokens[self.index]

    def take(self):
        token = self.peek()
        self.index += 1
        if token.kind in OPERATORS:
            self.highlight(token, "operator")
        return token

    def expect(self, kind, message):
        if self.peek().kind != kind:
            raise SyntaxIssue(self.peek(), message)
        return self.take()

    def skip_blanks(self):
        while self.peek().kind == "blank":
            self.take()

    def parse(self):
        self.skip_blanks()
        while self.peek().kind != "eof":
            first_symbol = len(self.symbols)
            self.owner = None
            try:
                self.statement()
                if self.peek().kind not in {"blank", "eof"}:
                    raise SyntaxIssue(self.peek(), "Expected a blank line")
            except (SyntaxIssue, RecursionError) as issue:
                del self.symbols[first_symbol:]
                if isinstance(issue, RecursionError):
                    message = "Choices are nested too deeply"
                    issue = SyntaxIssue(self.peek(), message)
                self.diagnostics.append((issue.token, issue.message, 1))
                while self.peek().kind not in {"blank", "eof"}:
                    self.take()
            self.skip_blanks()

    def statement(self):
        token = self.peek()
        following = self.tokens[self.index + 1]
        if token.kind == "identifier" and following.kind == "=":
            self.owner = self.source[token.start:token.end]
            self.alias(self.take(), definition=True)
            self.take()
            self.skip_blanks()
        self.trace()

    def alias(self, token, definition=False):
        name = self.source[token.start:token.end]
        self.symbols.append(
            Symbol(token, name, self.notation, self.owner, definition)
        )
        self.highlight(token, "macro", int(definition))

    def trace(self, in_choice=False, relative=False):
        self.step(in_choice, relative)
        while self.peek().kind == "->":
            self.take()
            self.skip_blanks()
            if self.peek().kind == "...":
                self.take()
                self.skip_blanks()
                self.expect("->", "Expected '->' after '...'")
                self.skip_blanks()
            self.step(in_choice)

    def choice(self, relative):
        self.take()
        self.skip_blanks()
        self.trace(in_choice=True, relative=relative)
        self.expect("|", "A choice needs at least two alternatives")
        while True:
            self.skip_blanks()
            self.trace(in_choice=True, relative=relative)
            if self.peek().kind != "|":
                break
            self.take()
        self.expect("}", "Expected '}' or another alternative")

    def step(self, in_choice, relative=False):
        previous_tag = None
        kind = self.peek().kind
        if kind == "tag":
            previous_tag = self.tag()
            self.check_tag_pair(None, previous_tag)
        elif relative:
            message = "An attached alternative starts with a tag"
            raise SyntaxIssue(self.peek(), message)
        elif kind == "{":
            self.choice(relative=False)
        elif kind == "method":
            self.highlight(self.take(), "function")
            self.expect("arguments", "Expected method arguments")
        elif kind == "location":
            self.highlight(self.take(), "namespace")
        elif kind == "identifier":
            self.alias(self.take())
        else:
            raise SyntaxIssue(self.peek(), "Expected a trace step")

        if in_choice:
            self.skip_blanks()
        while self.peek().kind in {"tag", "{"}:
            if self.peek().kind == "tag":
                current_tag = self.tag()
                self.check_tag_pair(previous_tag, current_tag)
                previous_tag = current_tag
            else:
                self.check_tag_pair(previous_tag, None)
                previous_tag = None
                self.choice(relative=True)
            if in_choice:
                self.skip_blanks()
        self.check_tag_pair(previous_tag, None)

    def tag(self):
        token = self.take()
        start, end = token.start, token.end
        self.highlight(Token("bracket", start, start + 1), "operator")
        self.highlight(Token("bracket", end - 1, end), "operator")
        match = TAG_KEY.match(self.source, start + 1, end - 1)
        key = match.group() if match else None
        if match:
            self.highlight(Token("key", *match.span()), "keyword")
            if self.notation == "ivun" and key in {"input", "bind"}:
                self.binding(token, key, match.end() + 1)
        return key, token

    def binding(self, token, key, start):
        tag_end = token.end - 1
        name = BINDING_NAME.match(self.source, start, tag_end)
        if name:
            body = self.source[name.end():tag_end]
            equals = type_separator(body)
            type_text = body if equals is None else body[:equals]
            expression = "" if equals is None else body[equals + 1:]
            if type_text.strip() and (
                (key == "input" and equals is None)
                or (key == "bind" and expression.strip())
            ):
                self.highlight(Token("binding", *name.span(1)), "variable", 1)
                return
        form = "name : type" if key == "input" else "name : type = expression"
        self.diagnostics.append((token, f"Expected [{key}: {form}]", 1))

    def check_tag_pair(self, previous, current):
        if self.notation != "ivun":
            return
        previous_key = previous[0] if previous else None
        current_key = current[0] if current else None
        if previous_key == "checks" and current_key != "on-fail":
            message = "Follow [checks: ...] with [on-fail: ...]"
            self.diagnostics.append((previous[1], message, 1))
        if current_key == "on-fail" and previous_key != "checks":
            message = "[on-fail: ...] needs a preceding [checks: ...]"
            self.diagnostics.append((current[1], message, 1))


def type_separator(body):
    depth = 0
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 2
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif char == "=" and depth == 0:
            return index
        index += 1
    return None


class Document:
    def __init__(self, source, language):
        self.source = source.replace("\r\n", "\n").replace("\r", "\n")
        self.lines = [0]
        self.lines.extend(
            match.end() for match in re.finditer("\n", self.source)
        )
        self.highlights = []
        self.diagnostics = []
        self.symbols = []
        self.definitions = {}

        for notation, start, end in blocks(self.source, language):
            block = Block(self.source, notation, start, end)
            block.parse()
            self.highlights.extend(block.highlights)
            self.diagnostics.extend(block.diagnostics)
            self.symbols.extend(block.symbols)

        for symbol in self.symbols:
            if symbol.definition:
                key = self.symbol_key(symbol)
                self.definitions.setdefault(key, []).append(symbol)
        self.check_aliases()

    @staticmethod
    def symbol_key(symbol):
        return symbol.notation, symbol.name

    def check_aliases(self):
        edges = {}
        for symbol in self.symbols:
            key = self.symbol_key(symbol)
            definitions = self.definitions.get(key, [])
            if len(definitions) > 1:
                message = f"Multiple definitions for alias {symbol.name}"
                self.diagnostics.append((symbol.token, message, 1))
            elif not definitions:
                message = f"No local definition for alias {symbol.name}"
                self.diagnostics.append((symbol.token, message, 2))
            elif not symbol.definition and symbol.owner is not None:
                owner = symbol.notation, symbol.owner
                edges.setdefault(owner, []).append(symbol)

        # Walk the alias graph without recursively expanding fragments.
        active = set()
        visited = set()
        for origin in edges:
            if origin in visited:
                continue
            active.add(origin)
            stack = [(origin, iter(edges[origin]))]
            while stack:
                node, references = stack[-1]
                reference = next(references, None)
                if reference is None:
                    stack.pop()
                    active.remove(node)
                    visited.add(node)
                    continue
                key = self.symbol_key(reference)
                if key in active:
                    message = f"Cyclic alias reference to {reference.name}"
                    self.diagnostics.append((reference.token, message, 1))
                elif key not in visited:
                    active.add(key)
                    stack.append((key, iter(edges.get(key, ()))))

    def position(self, offset):
        line = bisect_right(self.lines, offset) - 1
        return {
            "line": line,
            "character": utf16_length(self.source[self.lines[line]:offset]),
        }

    def range(self, token):
        return {
            "start": self.position(token.start),
            "end": self.position(token.end),
        }

    def symbol_at(self, position):
        # Convert each symbol to the protocol's UTF-16 coordinates. Symbols
        # are single-line spans and exclude their trailing whitespace.
        line, character = position["line"], position["character"]
        if not 0 <= line < len(self.lines):
            return None
        start = self.lines[line]
        end = (
            self.lines[line + 1] if line + 1 < len(self.lines) else len(self.source)
        )
        for symbol in self.symbols:
            token = symbol.token
            if start <= token.start < end:
                column = utf16_length(self.source[start:token.start])
                length = token.end - token.start
                if column <= character < column + length:
                    return symbol
        return None


def utf16_length(text):
    return len(text.encode("utf-16-le")) // 2
