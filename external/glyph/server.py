"""The glyph language server for specification notation files and fences."""

import json
import sys

from parser import Document, utf16_length

TOKEN_TYPES = [
    "comment", "function", "namespace", "macro", "keyword", "operator", "variable",
]
CAPABILITIES = {
    "textDocumentSync": {"openClose": True, "change": 1},
    "definitionProvider": True,
    "referencesProvider": True,
    "documentSymbolProvider": True,
    "foldingRangeProvider": True,
    "semanticTokensProvider": {
        "legend": {"tokenTypes": TOKEN_TYPES, "tokenModifiers": ["declaration"]},
        "full": True,
    },
}


def read_message():
    headers = {}
    while line := sys.stdin.buffer.readline():
        if not line.strip():
            length = int(headers[b"content-length"])
            return json.loads(sys.stdin.buffer.read(length))
        name, value = line.split(b":", 1)
        headers[name.lower()] = value.strip()
    return None


def send(**fields):
    body = json.dumps({"jsonrpc": "2.0", **fields}).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
    sys.stdout.buffer.write(header)
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def location(uri, document, symbol):
    return {"uri": uri, "range": document.range(symbol.token)}


def semantic_tokens(document):
    data = []
    last_line, last_column = 0, 0
    for start, end, style, modifiers in sorted(document.highlights):
        position = document.position(start)
        line, column = position["line"], position["character"]
        data.extend([
            line - last_line,
            column - last_column if line == last_line else column,
            utf16_length(document.source[start:end]),
            TOKEN_TYPES.index(style),
            modifiers,
        ])
        last_line, last_column = line, column
    return {"data": data}


class Server:
    def __init__(self):
        self.documents = {}
        self.shutting_down = False

    def update(self, uri, source, language, version):
        document = Document(source, language)
        self.documents[uri] = document, language
        diagnostics = [
            {
                "range": document.range(token),
                "severity": severity,
                "message": message,
                "source": "glyph",
            }
            for token, message, severity in document.diagnostics
        ]
        send(method="textDocument/publishDiagnostics", params={
            "uri": uri, "version": version, "diagnostics": diagnostics,
        })

    def dispatch(self, method, params):
        if method == "initialize":
            return {
                "capabilities": CAPABILITIES,
                "serverInfo": {"name": "glyph"},
            }
        if method == "shutdown":
            self.shutting_down = True
            return None

        uri = params["textDocument"]["uri"]
        if method == "textDocument/didOpen":
            item = params["textDocument"]
            self.update(uri, item["text"], item["languageId"], item["version"])
        elif method == "textDocument/didChange":
            _, language = self.documents[uri]
            self.update(uri, params["contentChanges"][-1]["text"], language,
                        params["textDocument"]["version"])
        elif method == "textDocument/didClose":
            self.documents.pop(uri, None)
            send(method="textDocument/publishDiagnostics",
                 params={"uri": uri, "diagnostics": []})
        elif uri in self.documents:
            return self.query(method, uri, params)
        return None

    def query(self, method, uri, params):
        document, _ = self.documents[uri]
        if method == "textDocument/semanticTokens/full":
            return semantic_tokens(document)
        if method == "textDocument/foldingRange":
            return [
                {"startLine": first, "endLine": last, "kind": "region"}
                for first, last in sorted(document.fold_ranges)
            ]
        if method == "textDocument/documentSymbol":
            return [
                {"name": symbol.name, "kind": 14,
                 "location": location(uri, document, symbol)}
                for symbol in document.symbols if symbol.definition
            ]

        symbol = document.symbol_at(params["position"])
        if symbol is None:
            return None
        key = document.symbol_key(symbol)
        definitions = document.definitions.get(key, [])
        if len(definitions) != 1:
            return None
        if method == "textDocument/definition":
            return location(uri, document, definitions[0])
        include = params["context"]["includeDeclaration"]
        return [
            location(uri, document, item)
            for item in document.symbols
            if document.symbol_key(item) == key
            and (include or not item.definition)
        ]


def main():
    server = Server()
    methods = {
        "initialize", "shutdown", "textDocument/didOpen",
        "textDocument/didChange", "textDocument/didClose",
        "textDocument/semanticTokens/full", "textDocument/documentSymbol",
        "textDocument/foldingRange",
        "textDocument/definition", "textDocument/references",
    }
    while message := read_message():
        method = message.get("method")
        if method == "exit":
            return 0 if server.shutting_down else 1
        has_id = "id" in message
        try:
            if server.shutting_down:
                if has_id:
                    send(id=message["id"], error={
                        "code": -32600, "message": "Server is shutting down",
                    })
            elif method in methods:
                result = server.dispatch(method, message.get("params") or {})
                if has_id:
                    send(id=message["id"], result=result)
            elif has_id:
                send(id=message["id"],
                     error={"code": -32601, "message": "Method not found"})
        except Exception as error:
            print(f"{method}: {error}", file=sys.stderr)
            if has_id:
                send(id=message["id"],
                     error={"code": -32603, "message": "Internal server error"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
