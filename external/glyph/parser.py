"""Parse EPHN and IVUN into source spans for glyph.

Shared EBNF for Exception Propagation and Handling Notation (EPHN) and
Input Validation and Usage Notation (IVUN)

Unquoted brackets mark optional elements. Unquoted braces mark repetition.

    statement       = definition | trace ;
    definition      = identifier, "=", trace ;
    trace           = step, { continuation } ;
    continuation    = "->", [ "...", "->" ], step ;
    step            = primary, { tag | attached-choice } ;
    primary         = method | location-label | alias-reference | choice | tag ;

    choice          = "{", trace, "|", trace, { "|", trace }, "}" ;
    attached-choice = "{", relative-trace, "|", relative-trace,
                      { "|", relative-trace }, "}" ;
    relative-trace  = relative-step, { continuation } ;
    relative-step   = tag, { tag | attached-choice } ;

    tag             = "[", tag-text, "]" ;
    tag-text        = { tag-character | escape | "[", tag-text, "]" } ;
    escape          = backslash, character ;

    method           = method-name, "(", method-arguments, ")" ;
    method-name      = identifier-start, { method-name-character } ;
    method-name-character = label-character | horizontal-space ;
    location-label   = label-word, horizontal-spacing, label-word,
                       { horizontal-spacing, label-word } ;
    label-word       = identifier-start, { label-character } ;
    label-character  = identifier-start | digit | "$" | "." | ":" | "#" |
                       apostrophe ;
    horizontal-spacing = horizontal-space, { horizontal-space } ;
    method-arguments = { argument-character | escape |
                         "(", method-arguments, ")" } ;
    alias-reference  = identifier ;
    identifier       = identifier-start, { identifier-start | digit | "$" } ;
    identifier-start = letter | "_" ;
    letter            = ? ASCII letter A-Z or a-z ? ;
    digit             = ? ASCII digit 0-9 ? ;
    apostrophe        = ? ASCII character 0x27 ? ;
    backslash         = ? ASCII character 0x5C ? ;
    horizontal-space  = ? ASCII space or tab ? ;
    character         = ? any input character ? ;
    argument-character = ? any character except parentheses or backslash ? ;
    tag-character      = ? any character except brackets or backslash ? ;

    comment-line      = { horizontal-space }, "//", { comment-character } ;
    comment-character = ? any input character except CR or LF ? ;

Method names and location labels occupy one line. Horizontal space before a
method's opening parenthesis is ignored. A location label has at least two
words. A single bare identifier is an alias reference.

Whitespace separates tokens outside names, labels, arguments, and tags. A
complete statement ends at a top-level blank line or at the end of its
notation block. Statements continue across blank lines within choices,
method arguments, and tags. Outside arguments and tags, remove comment
lines and their line endings before applying the blank-line rule. Within
arguments and tags, operators and comment markers are ordinary text.

A choice that follows a step without an arrow branches at that step. A
tag-only step needs a current location unless it introduces a standalone
[boundary: ...] or starts an IVUN alternative with [if: ...].

IVUN EBNF for input and binding tags

    input-tag       = "[", "input:", spacing, identifier, spacing, ":",
                      spacing, type-text, "]" ;
    bind-tag        = "[", "bind:", spacing, identifier, spacing, ":",
                      spacing, type-text, "=", spacing, expression-text, "]" ;
    type-text       = type-unit, { type-unit } ;
    type-unit       = type-character | escape | "[", tag-text, "]" ;
    type-character  = ? any character except "[", "]", backslash, or "=" ? ;
    expression-text = expression-unit, { expression-unit } ;
    expression-unit = tag-character | escape | "[", tag-text, "]" ;
    spacing         = { horizontal-space | newline } ;
    newline         = ? ASCII line feed ? ;

The type and expression must each contain non-whitespace text. In a bind
tag, the first unescaped top-level equals sign separates the type from the
expression. An IVUN [checks: ...] tag is followed immediately by its
[on-fail: ...] tag.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass

from markdown_blocks import blocks
from validation import Choice, Tag, validate

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9$]*")
LABEL_WORD = r"[A-Za-z_][A-Za-z_0-9$.:#']*"
LABEL = re.compile(rf"{LABEL_WORD}(?:[ \t]+{LABEL_WORD})+")
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9$.:#' \t]*")
TAG_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(?=:)")
BINDING_NAME = re.compile(r"[ \t\n]*([A-Za-z_][A-Za-z_0-9$]*)[ \t\n]*:")
COMMENT = re.compile(r"[ \t]*(//[^\n]*)")
BLANK = re.compile(r"[ \t]*\n")
STATEMENT_GAP = re.compile(r"\n[ \t]*\n")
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


def balanced(text, start, opener, closer, unclosed):
    if start in unclosed:
        return None
    openings = [start]
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == opener:
            openings.append(index)
        elif char == closer:
            openings.pop()
            if not openings:
                return index + 1
        index += 1
    # Recovery can restart at another opener from this same scan.
    unclosed.update(openings)
    return None


def tokenize(text):
    index = 0
    unclosed = set()
    while index < len(text):
        if index == 0 or text[index - 1] == "\n":
            match = COMMENT.match(text, index)
            if match:
                yield Token("comment", *match.span(1))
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
            end = balanced(text, index, char, closer, unclosed)
            if end is None:
                yield Token("error", index, index + 1, f"Expected '{closer}'")
                # Blank lines are legal inside a balanced tag or argument.
                # Recover at one only after ruling out a matching delimiter.
                gap = STATEMENT_GAP.search(text, index)
                index = gap.start() + 1 if gap else len(text)
                continue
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
    def __init__(self, source, notation, start, body):
        self.source = source
        self.start = start
        self.body = body
        self.notation = notation
        self.highlights = []
        self.diagnostics = []
        self.symbols = []
        self.statements = []
        self.tokens = []
        self.index = 0
        self.owner = None

        for token in tokenize(body):
            token.start += start
            token.end += start
            if token.kind == "comment":
                self.highlight(token, "comment")
            else:
                self.tokens.append(token)

    def folding_ranges(self, lines):
        # Match tokens so folds also work while a choice is being edited.
        openings = []
        ranges = []
        for token in self.tokens:
            if token.kind == "{":
                openings.append(bisect_right(lines, token.start) - 1)
            elif token.kind == "}" and openings:
                first = openings.pop()
                last = bisect_right(lines, token.start) - 1
                if first < last:
                    ranges.append((first, last))

        # A shared closer/opener line belongs to the choice starting there.
        opening_lines = {first for first, _ in ranges}
        for first, last in ranges:
            if last in opening_lines:
                last -= 1
            if first < last:
                yield first, last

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
                trace = self.statement()
                if self.peek().kind not in {"blank", "eof"}:
                    raise SyntaxIssue(self.peek(), "Expected a blank line")
                self.statements.append((self.owner, trace))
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
        return self.trace()

    def alias(self, token, definition=False):
        name = self.source[token.start:token.end]
        self.symbols.append(
            Symbol(token, name, self.notation, self.owner, definition)
        )
        self.highlight(token, "macro", int(definition))

    def trace(self, in_choice=False, relative=False):
        nodes = []
        self.step(nodes, in_choice, relative, alternative=in_choice)
        while self.peek().kind == "->":
            self.take()
            self.skip_blanks()
            if self.peek().kind == "...":
                self.take()
                self.skip_blanks()
                self.expect("->", "Expected '->' after '...'")
                self.skip_blanks()
            self.step(nodes, in_choice)
        return nodes

    def choice(self, relative):
        self.take()
        self.skip_blanks()
        alternatives = [self.trace(in_choice=True, relative=relative)]
        self.expect("|", "A choice needs at least two alternatives")
        while True:
            self.skip_blanks()
            alternatives.append(self.trace(in_choice=True, relative=relative))
            if self.peek().kind != "|":
                break
            self.take()
        self.expect("}", "Expected '}' or another alternative")
        return Choice(alternatives)

    def step(self, nodes, in_choice, relative=False, alternative=False):
        previous_tag = None
        kind = self.peek().kind
        if kind == "tag":
            previous_tag = self.tag(
                standalone=not relative, alternative=alternative
            )
            nodes.append(previous_tag)
            self.check_tag_pair(None, previous_tag)
        elif relative:
            message = "An attached alternative starts with a tag"
            raise SyntaxIssue(self.peek(), message)
        elif kind == "{":
            nodes.append(self.choice(relative=False))
        elif kind == "method":
            token = self.take()
            nodes.append(token)
            self.highlight(token, "function")
            self.expect("arguments", "Expected method arguments")
        elif kind == "location":
            token = self.take()
            nodes.append(token)
            self.highlight(token, "namespace")
        elif kind == "identifier":
            token = self.take()
            nodes.append(token)
            self.alias(token)
        else:
            raise SyntaxIssue(self.peek(), "Expected a trace step")

        if in_choice:
            self.skip_blanks()
        while self.peek().kind in {"tag", "{"}:
            if self.peek().kind == "tag":
                current_tag = self.tag()
                nodes.append(current_tag)
                self.check_tag_pair(previous_tag, current_tag)
                previous_tag = current_tag
            else:
                self.check_tag_pair(previous_tag, None)
                previous_tag = None
                nodes.append(self.choice(relative=True))
            if in_choice:
                self.skip_blanks()
        self.check_tag_pair(previous_tag, None)

    def tag(self, standalone=False, alternative=False):
        token = self.take()
        start, end = token.start, token.end
        self.highlight(Token("bracket", start, start + 1), "operator")
        self.highlight(Token("bracket", end - 1, end), "operator")
        match = TAG_KEY.match(self.source, start + 1, end - 1)
        key = match.group() if match else None
        binding = None
        boundary = None
        if match:
            self.highlight(Token("key", *match.span()), "keyword")
            if self.notation != "ephn" and key in {"input", "bind"}:
                binding = self.binding(token, key, match.end() + 1)
            if standalone and key == "boundary":
                first = match.end() + 1 - self.start
                content = self.body[first:end - 1 - self.start]
                boundary = " ".join(content.split())
        return Tag(token, key, binding, boundary, alternative)

    def binding(self, token, key, start):
        tag_end = token.end - 1 - self.start
        name = BINDING_NAME.match(self.body, start - self.start, tag_end)
        if name:
            body = self.body[name.end():tag_end]
            equals = type_separator(body)
            type_text = body if equals is None else body[:equals]
            expression = "" if equals is None else body[equals + 1:]
            if type_text.strip() and (
                (key == "input" and equals is None)
                or (key == "bind" and expression.strip())
            ):
                first, last = name.span(1)
                binding = Token(
                    "binding", first + self.start, last + self.start
                )
                self.highlight(binding, "variable", 1)
                return name.group(1)
        form = "name : type" if key == "input" else "name : type = expression"
        self.diagnostics.append((token, f"Expected [{key}: {form}]", 1))

    def check_tag_pair(self, previous, current):
        if self.notation == "ephn":
            return
        previous_key = previous.key if previous else None
        current_key = current.key if current else None
        if previous_key == "checks" and current_key != "on-fail":
            message = "Follow [checks: ...] with [on-fail: ...]"
            self.diagnostics.append((previous.token, message, 1))
        if current_key == "on-fail" and previous_key != "checks":
            message = "[on-fail: ...] needs a preceding [checks: ...]"
            self.diagnostics.append((current.token, message, 1))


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
        self.fold_ranges = set()
        self.symbols = []
        self.definitions = {}
        traces = {}
        standalone = []

        for notation, start, body in blocks(self.source, language):
            block = Block(self.source, notation, start, body)
            block.parse()
            self.highlights.extend(block.highlights)
            self.diagnostics.extend(block.diagnostics)
            self.symbols.extend(block.symbols)
            self.fold_ranges.update(block.folding_ranges(self.lines))
            for owner, trace in block.statements:
                if owner is None:
                    standalone.append((notation, trace))
                else:
                    traces[notation, owner] = trace

        for symbol in self.symbols:
            if symbol.definition:
                key = self.symbol_key(symbol)
                self.definitions.setdefault(key, []).append(symbol)
        aliases = {}
        for key in self.check_aliases():
            definition, = self.definitions[key]
            aliases[key] = validate(
                self, traces[key], key[0], aliases, definition
            )
        for notation, trace in standalone:
            validate(self, trace, notation, aliases)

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
        ordered = []
        cyclic = set()
        for origin, definitions in self.definitions.items():
            if origin in visited or len(definitions) != 1:
                continue
            active.add(origin)
            stack = [(origin, iter(edges.get(origin, ())))]
            while stack:
                node, references = stack[-1]
                reference = next(references, None)
                if reference is None:
                    stack.pop()
                    active.remove(node)
                    visited.add(node)
                    ordered.append(node)
                    continue
                key = self.symbol_key(reference)
                if key in active:
                    message = f"Cyclic alias reference to {reference.name}"
                    self.diagnostics.append((reference.token, message, 1))
                    for member, _ in reversed(stack):
                        cyclic.add(member)
                        if member == key:
                            break
                elif key not in visited:
                    active.add(key)
                    stack.append((key, iter(edges.get(key, ()))))
        return [key for key in ordered if key not in cyclic]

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
