import unittest

from parser import Document


def messages(document):
    return [message for _, message, _ in document.diagnostics]


class ParserTest(unittest.TestCase):
    def test_unclosed_delimiters_preserve_later_alias(self):
        for broken, delimiter in [("A() -> [boundary: here", "]"),
                                  ("A(", ")")]:
            with self.subTest(broken=broken):
                source = f"LATER\n\n{broken}\n\nLATER = B()\n"
                document = Document(source, "ephn")
                self.assertEqual(messages(document), [f"Expected '{delimiter}'"])
                definition, = document.definitions["ephn", "LATER"]
                self.assertEqual(document.position(definition.token.start),
                                 {"line": 4, "character": 0})

    def test_balanced_delimiters_keep_internal_blank_lines(self):
        document = Document("A(first\n\nlast) [throws: first\n\nlast]", "ephn")
        self.assertEqual(messages(document), [])

    def test_multiple_unclosed_tags_report_all_statements(self):
        document = Document("A() -> [unclosed\n\n" * 100, "ephn")
        self.assertEqual(messages(document), ["Expected ']'"] * 100)

    def test_locationless_tags_and_standalone_boundaries(self):
        for notation, tag in [("ephn", "[throws: E]"),
                              ("ivun", "[input: x : int]")]:
            with self.subTest(notation=notation):
                self.assertEqual(messages(Document(tag, notation)), [
                    "A tag-only step needs a current location"
                ])
                self.assertEqual(messages(Document(
                    f"[boundary: dispatch] -> {tag}", notation
                )), [])

    def test_ivun_choice_guards_and_disjoint_bindings(self):
        document = Document(
            "{ [if: ok] -> A() [bind: x : int = 1]"
            " | [if: fail] -> B() [bind: x : int = 2] }", "ivun"
        )
        self.assertEqual(messages(document), [])

    def test_ivun_rebinding_on_a_path_through_a_forward_alias(self):
        document = Document(
            "A() [input: x : int] -> F\n\n"
            "F = G\n\nG = B() [bind: x : int = 2]", "ivun"
        )
        self.assertEqual(messages(document), [
            "Binding x may already exist on this path"
        ])

    def test_ivun_rebinding_in_same_step(self):
        document = Document("A() [input: x : int] [bind: x : int = 2]", "ivun")
        self.assertEqual(messages(document), [
            "Binding x may already exist on this path"
        ])

    def test_ivun_binding_from_ended_path_does_not_continue(self):
        document = Document(
            "F = A() { [if: stop] [input: x : int] [end: stop]"
            " | [if: keep going] }\n\nF -> B() [bind: x : int = 2]", "ivun"
        )
        self.assertEqual(messages(document), [])

    def test_alias_join_requires_common_continuing_endpoint(self):
        for notation, ended in [("ephn", "[returns: fallback]"),
                                ("ivun", "[end: fallback]")]:
            with self.subTest(notation=notation):
                divergent = "F = { A() | B() }\n\nF -> C()"
                self.assertEqual(messages(Document(divergent, notation)), [
                    "Alias F has different continuing endpoints"
                ])
                joined = "F = { A() | B() } -> Join()\n\nF -> C()"
                self.assertEqual(messages(Document(joined, notation)), [])
                terminated = f"F = {{ A() {ended} | B() }}\n\nF -> C()"
                self.assertEqual(messages(Document(terminated, notation)), [])

    def test_tag_alias_can_preserve_each_callers_location(self):
        document = Document(
            "F = [uses: x]\n\n{ A() | B() } -> F -> C()", "ivun"
        )
        self.assertEqual(messages(document), [])

    def test_ephn_checks_inherited_endpoint_at_use(self):
        definition = "F = { [action: use caller] | A() }\n\n"
        self.assertEqual(messages(Document(definition + "A() -> F", "ephn")), [])
        self.assertEqual(messages(Document(definition + "B() -> F", "ephn")), [
            "Alias F has different continuing endpoints"
        ])

    def test_cycle_diagnostic_with_forward_references(self):
        document = Document("F = G\n\nG = H\n\nH = F\n\nF", "ephn")
        self.assertEqual(messages(document), ["Cyclic alias reference to F"])


class BareGlyphTest(unittest.TestCase):
    def test_folds_keep_neighboring_choices_separate(self):
        document = Document(
            "Outer = {\n"
            "  {\n"
            "    A() [action: text\n    {\n    }]\n"
            "    | B(\n      {\n      })\n"
            "  } | {\n"
            "    // } {\n"
            "    C()\n    | D()\n"
            "  }\n"
            "  | { E() | F() }\n"
            "}\n\nIncomplete = {\n  G()\n",
            "glyph",
        )
        self.assertEqual(document.fold_ranges, {(0, 14), (1, 7), (8, 12)})

    def test_mixed_traces_highlight_and_resolve_bare_aliases(self):
        source = (
            "ReadFailure = ReadConfig() [throws: IOException]\n\n"
            "VerifyPath = ReadConfig(String) [input: path : String]\n"
            "  [checks: path is readable] [on-fail: return an error]\n\n"
            "ReadFailure -> LoadConfig() [catches: IOException]\n\n"
            "VerifyPath\n"
        )
        document = Document(source, "glyph")
        self.assertEqual(messages(document), [])
        self.assertCountEqual(document.definitions, [
            ("glyph", "ReadFailure"), ("glyph", "VerifyPath"),
        ])
        highlights = [(source[start:end], style)
                      for start, end, style, _ in document.highlights]
        self.assertIn(("throws", "keyword"), highlights)
        self.assertIn(("path", "variable"), highlights)

    def test_both_terminal_tags_end_an_alias_branch(self):
        for terminal in ("returns", "end"):
            with self.subTest(terminal=terminal):
                document = Document(
                    f"F = {{ A() [{terminal}: fallback] | B() }}\n\n"
                    "F -> C()", "glyph"
                )
                self.assertEqual(messages(document), [])


class FencedDocumentTest(unittest.TestCase):
    def test_folds_are_limited_to_each_notation_fence(self):
        document = Document(
            "{\nprose\n}\n\n"
            "```python\n{\nother language\n}\n```\n\n"
            "```ephn\nIncomplete = {\n```\n\n"
            "> ~~~{.ivun}\n> }\n> A() -> {\n> B()\n> | C()\n> }\n> ~~~\n",
            "markdown",
        )
        self.assertEqual(document.fold_ranges, {(16, 19)})

    def test_glyph_scopes_aliases_by_notation(self):
        document = Document(
            "```ephn\nRead = ReadConfig() [throws: IOException]\n```\n\n"
            "```ivun\nRead = ReadConfig(String) [input: path : String]\n```\n\n"
            "```ephn\nRead\n```\n\n"
            "```ivun\nRead\n```\n", "glyph"
        )
        self.assertEqual(messages(document), [])
        keys = [("ephn", "Read"), ("ivun", "Read")]
        self.assertCountEqual(document.definitions, keys)
        self.assertCountEqual(
            [document.symbol_key(symbol) for symbol in document.symbols
             if not symbol.definition],
            keys,
        )

    def test_quoted_fence_preserves_multiline_binding_column(self):
        document = Document(
            "> ```ivun\n> A() [input:\n>   x : int]\n> ```\n", "markdown"
        )
        self.assertEqual(messages(document), [])
        position, = [document.position(start)
                     for start, _, style, _ in document.highlights
                     if style == "variable"]
        self.assertEqual(position, {"line": 2, "character": 4})

    def test_pandoc_class_fence_inside_list(self):
        document = Document(
            "- Item\n\n  ~~~{#test .ephn}\n  [throws: E]\n  ~~~\n", "pandoc"
        )
        self.assertEqual(messages(document), [
            "A tag-only step needs a current location"
        ])
        token, _, _ = document.diagnostics[0]
        self.assertEqual(document.position(token.start),
                         {"line": 3, "character": 2})

    def test_comments_and_ordinary_code_fences_are_ignored(self):
        document = Document(
            "<!--\n```ephn\n[throws: E]\n```\n-->\n\n"
            "````text\n```ephn\n[throws: E]\n```\n````\n\n"
            "```ephn\nF = A()\n```\n", "markdown"
        )
        self.assertEqual(messages(document), [])
        self.assertIn(("ephn", "F"), document.definitions)


if __name__ == "__main__":
    unittest.main()
