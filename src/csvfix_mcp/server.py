#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""csvfix-mcp — a stdio MCP server for profiling & cleaning messy CSV/Excel.

Transport: newline-delimited JSON-RPC 2.0 over stdin/stdout (MCP stdio spec).
No third-party MCP SDK required — only pandas + openpyxl.

Run:
    uvx --from git+https://github.com/DaoYewochengla/csvfix-mcp csvfix-mcp
"""
import json
import sys
import traceback

from . import __version__, core

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "csvfix-mcp"

TOOLS = [
    {
        "name": "profile_table",
        "description": (
            "Inspect a messy CSV or Excel file before touching it. Returns the detected "
            "encoding (UTF-8 / GBK / GB18030 / Big5 ...), delimiter, real header row, row/column "
            "counts and per-column warnings such as mojibake, numbers stored as text, values with "
            "leading zeros, 16+ digit IDs Excel would round, mixed types, duplicate rows. "
            "Read-only: the file is never modified."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or relative path to a .csv/.xlsx/.xls/.tsv file."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "clean_table",
        "description": (
            "Clean a messy CSV/Excel file and write a tidy copy. Fixes: GBK/GB18030/Big5 mojibake, "
            "merged header cells, title/blank rows above the header, repeated header rows, "
            "duplicate column names, numbers stored as text with currency signs or full-width chars, "
            "leading/trailing spaces, empty rows/columns and duplicate data rows. "
            "Returns row counts before/after plus the output path and a JSON report path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Input file (.csv/.xlsx/.xls/.tsv)."},
                "output": {"type": "string", "description": "Optional output path. Defaults to <input>_clean.<format>."},
                "dedupe": {"type": "boolean", "description": "Drop duplicate data rows (default true)."},
                "format": {"type": "string", "enum": ["csv", "xlsx"], "description": "Output format (default csv, UTF-8 with BOM so Excel opens Chinese correctly)."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "merge_tables",
        "description": (
            "Merge several CSV/Excel files into one table by aligning column names, "
            "then optionally de-duplicate on a key column. Handles files that use different "
            "encodings and different column orders. Returns per-file row counts and the output path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "paths": {"type": "array", "items": {"type": "string"}, "description": "Two or more input files."},
                "output": {"type": "string", "description": "Output path (.csv or .xlsx)."},
                "key": {"type": "string", "description": "Optional column name to de-duplicate on; omit to de-duplicate on all columns."},
                "format": {"type": "string", "enum": ["csv", "xlsx"], "description": "Output format (default inferred from output extension)."},
            },
            "required": ["paths", "output"],
        },
    },
]


def _text(payload, is_error=False):
    body = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    res = {"content": [{"type": "text", "text": body}]}
    if is_error:
        res["isError"] = True
    return res


def call_tool(name, args):
    args = args or {}
    if name == "profile_table":
        return core.profile_file(args["path"])
    if name == "clean_table":
        fmt = args.get("format", "csv")
        out = args.get("output")
        if out and out.lower().endswith(".xlsx"):
            fmt = "xlsx"
        return core.clean_file(
            args["path"],
            out_path=out,
            dedupe=bool(args.get("dedupe", True)),
            fmt=fmt,
        )
    if name == "merge_tables":
        fmt = args.get("format") or ("xlsx" if args["output"].lower().endswith(".xlsx") else "csv")
        return core.merge_files(args["paths"], args["output"], args.get("key"), fmt)
    raise KeyError(f"unknown tool: {name}")


def handle(msg):
    """Return a response dict, or None for notifications."""
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if mid is None and method:  # notification
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
                "instructions": (
                    "Tools for messy spreadsheets: profile_table first (diagnose), "
                    "clean_table to fix, merge_tables to combine files. "
                    "Great with Chinese/GBK CSV exports and Excel files with merged headers."
                ),
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            try:
                result = _text(call_tool(name, args))
            except Exception as e:  # tool errors go back as content, not protocol errors
                result = _text(f"{type(e).__name__}: {e}", is_error=True)
        elif method == "ping":
            result = {}
        elif method == "resources/list":
            result = {"resources": []}
        elif method == "prompts/list":
            result = {"prompts": []}
        else:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as e:  # pragma: no cover
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32603, "message": f"{type(e).__name__}: {e}",
                          "data": traceback.format_exc(limit=3)}}


def main():
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32700, "message": "parse error"}}) + "\n")
            out.flush()
            continue
        for m in (msg if isinstance(msg, list) else [msg]):
            resp = handle(m)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
