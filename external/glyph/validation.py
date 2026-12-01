"""Check locations and bindings along the parsed notation paths."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from parser import Token


@dataclass
class Tag:
    token: Token
    key: str | None
    binding: str | None
    boundary: str | None
    alternative: bool


@dataclass
class Choice:
    alternatives: list[list[Token | Tag | Choice]]


# An alias may use the caller's location. An external or invalid alias may
# supply a location we cannot identify from the current document.
CALLER = object()
UNKNOWN = object()
END_TAGS = {
    "ephn": {"returns"},
    "ivun": {"end"},
    "glyph": {"returns", "end"},
}


@dataclass
class Flow:
    locations: set
    bindings: set[str]


@dataclass
class Summary:
    flow: Flow
    declared: set[str]
    needs_location: bool = False


def written_endpoints(locations):
    return locations - {None, UNKNOWN, CALLER}


class Validator:
    def __init__(self, document, notation, aliases, definition):
        self.document = document
        self.notation = notation
        self.aliases = aliases
        location = CALLER if definition else None
        self.result = Summary(Flow({location}, set()), set())

    def text(self, token):
        return self.document.source[token.start:token.end]

    def issue(self, token, message, severity=1):
        self.document.diagnostics.append((token, message, severity))

    def require_location(self, token, flow):
        if None in flow.locations:
            self.issue(token, "A tag-only step needs a current location")
        if CALLER in flow.locations:
            self.result.needs_location = True

    def bind(self, token, flow, names):
        # Conditions are descriptive text. After a choice, the union tracks
        # names bound on any continuing branch, so conflicts are warnings.
        for name in sorted(names & flow.bindings):
            message = f"Binding {name} may already exist on this path"
            self.issue(token, message, 2)
        self.result.declared.update(names)

    def tag(self, tag, flow):
        key = tag.key
        if tag.boundary is not None:
            flow.locations = {("boundary", tag.boundary)}
        elif not (key == "if" and tag.alternative and self.notation != "ephn"):
            self.require_location(tag.token, flow)

        if tag.binding is not None:
            self.bind(tag.token, flow, {tag.binding})
            flow.bindings.add(tag.binding)
        if key in END_TAGS[self.notation]:
            flow.locations.clear()

    def reference(self, token, flow, continues):
        name = self.text(token)
        alias = self.aliases.get((self.notation, name))
        if alias is None:
            flow.locations = {UNKNOWN}
            return

        if alias.needs_location:
            self.require_location(token, flow)
        self.bind(token, flow, alias.declared)
        flow.bindings.update(alias.flow.bindings)
        inherits_location = CALLER in alias.flow.locations
        endpoints = alias.flow.locations - {CALLER}
        written = written_endpoints(endpoints)
        if inherits_location:
            endpoints.update(flow.locations)
        flow.locations = endpoints
        # EPHN checks the definition's written endpoints. A join that
        # depends on the caller's location can only be checked at a use.
        check_join = (inherits_location and len(written) == 1
                      if self.notation == "ephn" else continues)
        if check_join and written and len(written_endpoints(endpoints)) > 1:
            message = f"Alias {name} has different continuing endpoints"
            self.issue(token, message, 2)

    def choice(self, choice, flow, continues):
        locations, bindings = set(), set()
        for alternative in choice.alternatives:
            branch = Flow(flow.locations.copy(), flow.bindings.copy())
            self.trace(alternative, branch, continues)
            if branch.locations:
                locations.update(branch.locations)
                bindings.update(branch.bindings)
        flow.locations, flow.bindings = locations, bindings

    def trace(self, nodes, flow, continues=False):
        for index, node in enumerate(nodes):
            if not flow.locations:
                break
            has_suffix = continues or index + 1 < len(nodes)
            if isinstance(node, Tag):
                self.tag(node, flow)
            elif isinstance(node, Choice):
                self.choice(node, flow, has_suffix)
            elif node.kind == "identifier":
                self.reference(node, flow, has_suffix)
            else:
                label = " ".join(self.text(node).split())
                flow.locations = {(node.kind, label)}


def validate(document, trace, notation, aliases, definition=None):
    validator = Validator(document, notation, aliases, definition)
    result = validator.result
    validator.trace(trace, result.flow)
    if (definition and notation == "ephn"
            and len(written_endpoints(result.flow.locations)) > 1):
        message = f"Alias {definition.name} has different continuing endpoints"
        validator.issue(definition.token, message, 2)
    return result
