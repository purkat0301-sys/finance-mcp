"""A minimal MCP server over stdio (newline-delimited JSON-RPC 2.0, handshake-era protocol versions)."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from . import __version__
from .tools import TOOLS, ToolError

SUPPORTED = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
MAX_LINE = 4 * 1024 * 1024

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603


def _error(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def tool_list() -> list[dict]:
    return [{"name": n, "description": d, "inputSchema": schema, "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}}
            for n, (d, schema, _) in TOOLS.items()]


def call_tool(name: str, args: Any) -> dict:
    if name not in TOOLS:
        raise KeyError(name)
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise TypeError("arguments must be an object")
    _, schema, fn = TOOLS[name]
    unknown = sorted(set(args) - set(schema["properties"]))
    try:
        if unknown:
            raise ToolError(f"unknown argument(s): {', '.join(unknown)}")
        result = fn(args)
    except ToolError as exc:
        return {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result, "isError": False}


def handle(msg: Any) -> dict | None:
    """One JSON-RPC message in, one response (or None for a notification) out."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
            return None  # a response to something we never sent
        return _error(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "invalid request")
    method, id_, params = msg["method"], msg.get("id"), msg.get("params")
    is_request = "id" in msg
    if not is_request:
        return None  # notifications (initialized, cancelled, ...) need no answer
    if isinstance(id_, bool) or not isinstance(id_, (int, str)):
        return _error(None, INVALID_REQUEST, "id must be a string or an integer")
    if params is not None and not isinstance(params, dict):
        return _error(id_, INVALID_PARAMS, "params must be an object")
    params = params or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED else SUPPORTED[0]
        return {"jsonrpc": "2.0", "id": id_, "result": {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                                                        "serverInfo": {"name": "finance-mcp", "version": __version__},
                                                        "instructions": "Exact decimal money arithmetic. Pass amounts as strings to keep every digit."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": tool_list()}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return _error(id_, INVALID_PARAMS, "name is required")
        try:
            return {"jsonrpc": "2.0", "id": id_, "result": call_tool(name, params.get("arguments"))}
        except KeyError:
            return _error(id_, INVALID_PARAMS, f"unknown tool: {name}")
        except TypeError as exc:
            return _error(id_, INVALID_PARAMS, str(exc))
        except Exception as exc:  # a bug here must not kill the server
            print(f"finance-mcp: internal error in {name}: {exc!r}", file=sys.stderr)
            return _error(id_, INTERNAL, "internal error")
    return _error(id_, METHOD_NOT_FOUND, f"method not found: {method}")


def serve(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    for line in stdin:
        if not line.strip():
            continue
        if len(line) > MAX_LINE:
            out: Any = _error(None, INVALID_REQUEST, "message too large")
        else:
            try:
                msg = json.loads(line)
            except (json.JSONDecodeError, RecursionError):
                out = _error(None, PARSE_ERROR, "parse error")
            else:
                if isinstance(msg, list):
                    out = _error(None, INVALID_REQUEST, "batches are not supported")
                else:
                    out = handle(msg)
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["-h"], ["--help"]):
        print("finance-mcp: an MCP server on stdio (no arguments). Add it to a client as command 'finance-mcp' or 'python -m finance_mcp'.\n"
              "  finance-mcp tools                 list the tools\n"
              "  finance-mcp call TOOL 'JSON'      run one tool from the shell, to try it without a client")
        return 0
    if argv[:1] == ["--version"]:
        print(f"finance-mcp {__version__}")
        return 0
    if argv[:1] == ["tools"]:
        for t in tool_list():
            print(f"{t['name']}: {t['description']}")
        return 0
    if argv[:1] == ["call"]:
        if len(argv) != 3:
            print("usage: finance-mcp call TOOL 'JSON arguments'", file=sys.stderr)
            return 2
        try:
            args = json.loads(argv[2])
            result = call_tool(argv[1], args)
        except KeyError:
            print(f"unknown tool: {argv[1]}", file=sys.stderr)
            return 2
        except (json.JSONDecodeError, TypeError) as exc:
            print(f"bad arguments: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result["structuredContent"], indent=1) if not result["isError"] else result["content"][0]["text"])
        return 1 if result["isError"] else 0
    if argv:
        print(f"unknown argument: {argv[0]} (try --help)", file=sys.stderr)
        return 2
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
