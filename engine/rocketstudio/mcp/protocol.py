"""The Model Context Protocol's messages (API-04; T25): one address, two generations of clients.

  2026-07-28     every request stands alone: its protocol version, the client's name and what the client can do travel in `params._meta`, the
                 method and the tool's name are repeated in the headers and must agree; `server/discover` says what the server is
  2025-11-25 and older     `initialize` first, then `notifications/initialized`; the version travels in a header afterwards

No network code here: `Protocol.handle(headers, body)` takes one POST and gives (HTTP status, answer or None). The server only has tools; it
opens no stream and sends nothing by itself.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
META = "io.modelcontextprotocol/"
MAX_BODY = 4_000_000
TOOLS_TTL_MS = 3_600_000

PARSE, INVALID, NO_METHOD, BAD_PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603
HEADER_MISMATCH, UNSUPPORTED_VERSION = -32020, -32022


class RpcError(Exception):
    def __init__(self, code: int, message: str, status: int = 200, data: Any = None):
        super().__init__(message)
        self.code, self.message, self.status, self.data = code, message, status, data


def _header(v: str | None) -> str | None:
    """A header's value; one that is not plain ASCII travels as =?base64?...?= (2026-07-28)."""
    m = re.fullmatch(r"=\?base64\?([A-Za-z0-9+/=]*)\?=", v or "")
    if not m:
        return v
    try:
        return base64.b64decode(m.group(1), validate=True).decode("utf-8")
    except ValueError:
        raise RpcError(HEADER_MISMATCH, "a header is not valid base64", 400) from None


class Protocol:
    def __init__(self, tools: Any, name: str, title: str, version: str, instructions: str):
        """tools: list() -> [tool definitions], call(name, arguments, client) -> result dict (KeyError for a name it does not have)."""
        self.tools, self.info, self.instructions = tools, {"name": name, "title": title, "version": version}, instructions

    # -------------------------------------------------------------------------------- one POST
    def handle(self, headers: Any, body: bytes) -> tuple[int, dict | None]:
        rid: Any = None
        try:
            try:
                msg = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                raise RpcError(PARSE, "the body is not JSON", 400) from None
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise RpcError(INVALID, "one JSON-RPC 2.0 message per request", 400)
            if "method" not in msg and ("result" in msg or "error" in msg):
                return 202, None                                              # an answer to a question this server never asks
            method, params = msg.get("method"), msg.get("params", {})
            if not isinstance(method, str) or not isinstance(params, dict):
                raise RpcError(INVALID, "a message has a method and an object of params", 400)
            if "id" not in msg:
                return 202, None                                              # a notification
            rid = msg["id"]
            if isinstance(rid, bool) or not isinstance(rid, (str, int)):
                rid = None
                raise RpcError(INVALID, "an id is a word or a whole number", 400)
            modern, client = self._version(headers, method, params)
            return 200, {"jsonrpc": "2.0", "id": rid, "result": self._answer(method, params, modern, client)}
        except RpcError as exc:
            return exc.status, {"jsonrpc": "2.0", "id": rid, "error": {"code": exc.code, "message": exc.message, **({"data": exc.data} if exc.data is not None else {})}}
        except Exception as exc:  # noqa: BLE001 - a fault of ours must not end the server
            return 200, {"jsonrpc": "2.0", "id": rid, "error": {"code": INTERNAL, "message": f"{type(exc).__name__}: {exc}"[:300]}}

    def _version(self, headers: Any, method: str, params: dict) -> tuple[bool, str]:
        """(is it the way of 2026-07-28, the client's name)."""
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        asked, header = meta.get(META + "protocolVersion"), headers.get("MCP-Protocol-Version")
        if asked is None and header != MODERN and method != "server/discover":
            if method != "initialize" and header is not None and header not in LEGACY:
                raise RpcError(UNSUPPORTED_VERSION, f"protocol version {header!r} is not supported", 400, {"supported": [MODERN, *LEGACY], "requested": header})
            who = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
            return False, str(who.get("name") or "")
        if asked is None and method != "server/discover":
            raise RpcError(BAD_PARAMS, f"params._meta[{META}protocolVersion] is missing", 400)
        version = asked if asked is not None else header
        if version is not None and version != MODERN:
            raise RpcError(UNSUPPORTED_VERSION, f"protocol version {version!r} is not supported this way", 400, {"supported": [MODERN, *LEGACY], "requested": version})
        want = {"MCP-Protocol-Version": MODERN, "Mcp-Method": method, **({"Mcp-Name": params.get("name")} if method == "tools/call" else {})}
        if asked is not None:
            for k, v in want.items():
                got = _header(headers.get(k))
                if got != v:
                    raise RpcError(HEADER_MISMATCH, f"the header {k} is {got!r}, the message says {v!r}", 400)
        who = meta.get(META + "clientInfo") if isinstance(meta.get(META + "clientInfo"), dict) else {}
        return True, str(who.get("name") or "")

    # -------------------------------------------------------------------------------- the methods
    def _answer(self, method: str, params: dict, modern: bool, client: str) -> dict:
        done = {"resultType": "complete"} if modern else {}
        if method == "server/discover":
            return {"resultType": "complete", "supportedVersions": [MODERN, *LEGACY], "capabilities": {"tools": {}}, "instructions": self.instructions, "ttlMs": TOOLS_TTL_MS, "cacheScope": "private",
                    "_meta": {META + "serverInfo": self.info}}
        if method == "initialize" and not modern:
            asked = params.get("protocolVersion")
            return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {"listChanged": False}}, "serverInfo": self.info, "instructions": self.instructions}
        if method == "ping" and not modern:
            return {}
        if method == "tools/list":
            return {**done, "tools": self.tools.list(), **({"ttlMs": TOOLS_TTL_MS, "cacheScope": "private"} if modern else {})}
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(args, dict):
                raise RpcError(BAD_PARAMS, "a call names a tool and gives an object of arguments")
            try:
                r = self.tools.call(name, args, client)
            except KeyError:
                raise RpcError(BAD_PARAMS, f"no tool {name!r}") from None
            return {**done, **r}
        raise RpcError(NO_METHOD, f"no method {method!r}", 404 if modern else 200)
