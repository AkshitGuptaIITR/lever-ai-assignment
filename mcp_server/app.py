"""The MCP server shell: role-gated tool list, one wrapper around every call, `/version`.

Uses the SDK's low-level Server (mcp 2.x: handlers are constructor arguments). Step 3.2a checked
on mcp 2.3.0 that (1) an unknown tool name reaches on_call_tool unchanged, so the
TOOL_NOT_AVAILABLE envelope is ours and not the SDK's; (2) the SDK does not validate call
arguments against the listed schema, so the wrapper does; (3) a handler that raises reaches the
client as a bare "Internal server error", so the wrapper never lets one escape.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import jsonschema
from mcp import types
from mcp.server.lowlevel import Server
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mcp_server.backend.base import BackendError
from mcp_server.backend.entities import EntityDirectory
from mcp_server.budget import CURRENT_BUDGET, Budget
from mcp_server.config import Config
from mcp_server.envelope import Envelope, refused, to_json, unknown
from mcp_server.logsetup import JsonlLog
from mcp_server.roles import ROLE_TOOLS
from mcp_server.tools.registry import REGISTRY, ToolContext, ToolSpec

_MAX_REASON = 300


@dataclass
class AppContext:
    config: Config
    log: JsonlLog
    version: dict[str, object]
    backend: Any = None  # a GlpiBackend; None only in the skeleton tests
    entities: EntityDirectory | None = None
    session_entity_id: int | None = None
    tools: dict[str, ToolSpec] = field(default_factory=dict)
    # Decision: one lock per process, held for a tool's whole sequence (lookup, write, readback),
    # so a readback's scope can never leak into another call (contract section 2).
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        # Decision: the role's registry is built from ROLE_TOOLS, so a tool that is not in the map
        # does not exist for this process. A name in the map with no handler stops startup rather
        # than silently shrinking the role.
        missing = [n for n in ROLE_TOOLS[self.config.role] if n not in REGISTRY]
        if missing:
            raise RuntimeError(f"ROLE_TOOLS names tools with no handler: {missing}")
        self.tools = {n: REGISTRY[n] for n in ROLE_TOOLS[self.config.role]}

    async def startup(self) -> None:
        """Contract section 2: health (inside open), initSession, resolve the entity, set the scope.

        Raises BackendError when the session entity cannot be resolved or the session cannot be
        opened; the server then does not come up (fail closed).
        """
        await self.backend.open()
        self.entities = EntityDirectory(self.config.entity_path, self.backend.entity_tree)
        await self.entities.load()
        session = await self.entities.resolve(self.config.entity_path)
        self.session_entity_id = session.id
        await self.backend.set_session_scope(session.id)
        self.log.emit(
            "startup",
            role=self.config.role,
            entity=self.config.entity_path,
            entity_id=session.id,
            seed_fingerprint=self.backend.seed_fingerprint,
            commit=self.version["commit"],
        )

    async def shutdown(self) -> None:
        if self.backend is not None:
            await self.backend.close()


def _one_line(text: str) -> str:
    return " ".join(str(text).split())[:_MAX_REASON]


def clean_args(args: Any) -> Any:
    """Drop null and blank-string arguments: a blank means unset, never a value (CLAUDE.md "Inputs").

    # Decision: done once, here, so no tool can read "" as a value, and a blank required input is
    # reported as missing (MISSING_REQUIRED_FIELD) rather than failing a type check.
    """
    if not isinstance(args, dict):
        return args
    return {k: v for k, v in args.items() if v is not None and not (isinstance(v, str) and not v.strip())}


def validate_args(spec: ToolSpec, args: Any) -> Envelope | None:
    """None when the arguments are fine, else a refusal. Never raises."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return refused("INVALID_VALUE", "tool arguments must be a JSON object")
    args = clean_args(args)
    required = spec.input_schema.get("required", [])
    blank = [
        f for f in required if args.get(f) is None or (isinstance(args.get(f), str) and not args[f].strip())
    ]
    if blank:
        # A missing or blank required input is reported before any other problem (contract section 7).
        return refused(
            "MISSING_REQUIRED_FIELD",
            f"required input missing or blank: {', '.join(blank)}",
            f"provide a non-blank value for: {', '.join(blank)}",
            {"fields": blank},
        )
    validator = jsonschema.Draft202012Validator(spec.input_schema)
    errors = sorted(validator.iter_errors(args), key=lambda e: list(e.absolute_path))
    if errors:
        first = errors[0]
        where = ".".join(str(p) for p in first.absolute_path) or "(arguments)"
        return refused(
            "INVALID_VALUE",
            _one_line(f"{where}: {first.message}"),
            "send arguments that match the tool's input schema",
            {"field": where},
        )
    return None


def _emit(app: AppContext, event: str, **fields: Any) -> None:
    """Log without ever raising: a broken log must not turn an answer into an exception."""
    try:
        app.log.emit(event, **fields)
    except Exception:  # noqa: BLE001  # Decision (BUG 2): nothing may raise outside the wrapper.
        pass


def _internal(app: AppContext, exc: BaseException | str, *, wrote: bool = False, glpi_id: int | None = None) -> Envelope:
    err_id = uuid.uuid4().hex[:8]
    line = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    _emit(app, "error", id=err_id, line=_one_line(line))
    if wrote:
        # Decision (BUG 1): a write was already forwarded, so the outcome is unknown, not a refusal.
        return unknown(f"an internal error (id {err_id}) happened after a write was sent; check before writing again", glpi_id)
    return refused("INTERNAL", f"internal error (id {err_id})", "see the server log for this id")


async def run_tool(app: AppContext, name: str, args: Any) -> Envelope:
    """The one wrapper every call goes through: it always returns an envelope and never raises."""
    t0 = time.monotonic()
    env: Envelope
    try:
        env = await _run_tool(app, name, args)
        if not isinstance(env, dict) or env.get("status") not in ("ok", "refused", "unknown"):
            env = _internal(app, f"tool {name} returned a malformed envelope")
    except BaseException as exc:  # noqa: BLE001
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise  # a cancelled call is the caller's to see; everything else becomes an envelope
        env = _internal(app, exc)
    _emit(app, "tool", name=name, status=env["status"], code=env.get("code"), ms=round((time.monotonic() - t0) * 1000))
    return env


async def _run_tool(app: AppContext, name: str, args: Any) -> Envelope:
    args = clean_args(args)
    spec = app.tools.get(name)
    if spec is None:
        return refused(
            "TOOL_NOT_AVAILABLE",
            f"tool {name!r} is not available to role {app.config.role!r}",
            "use a tool from this role's tool list",
        )
    if (bad := validate_args(spec, args)) is not None:
        return bad
    async with app.lock:
        budget = Budget(app.config.tool_budget_s)
        CURRENT_BUDGET.set(budget)
        ctx = ToolContext(app.config, app.log, budget, app.backend, app.entities, app.session_entity_id)
        try:
            async with asyncio.timeout(budget.seconds):
                return await spec.handler(ctx, args or {})
        except BackendError as exc:
            if budget.write_sent:
                # Decision (BUG 1): e.g. a readback that fails after the write went out.
                _emit(app, "error", id="after-write", line=_one_line(f"{exc.code}: {exc.reason}"))
                return unknown(f"{exc.code} after a write was sent: {exc.reason}", budget.glpi_id)
            try:
                # A read-side refusal raised inside a helper: already one sanitised line.
                return refused(exc.code, exc.reason, exc.resolve_hint, exc.details)
            except ValueError:
                # Decision (BUG 2): a BackendError with a code the contract does not define is our bug.
                return _internal(app, f"BackendError with undefined code {exc.code!r}")
        except TimeoutError:
            if budget.write_sent:
                return unknown(f"tool budget of {budget.seconds:g}s ran out after a write was sent", budget.glpi_id)
            return refused(
                "UPSTREAM_UNAVAILABLE",
                f"tool budget of {budget.seconds:g}s ran out before any write was sent",
                "retry the call",
            )
        except Exception as exc:  # noqa: BLE001  # Decision: nothing crosses the MCP boundary raw.
            return _internal(app, exc, wrote=budget.write_sent, glpi_id=budget.glpi_id)


def build_server(app: AppContext) -> Server:
    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=s.name,
                    description=s.description,
                    input_schema=s.input_schema,
                    annotations=types.ToolAnnotations(read_only_hint=(s.kind == "read")),
                )
                for s in app.tools.values()
            ]
        )

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        env = await run_tool(app, params.name, params.arguments)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=to_json(env))],
            structured_content=env,
            is_error=False,  # Decision: the envelope's own `status` carries success or refusal.
        )

    return Server(f"glpi-mcp-{app.config.role}", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def build_app(app: AppContext, server: Server | None = None) -> Starlette:
    async def version(request: Request) -> JSONResponse:
        return JSONResponse(app.version)

    starlette_app = (server or build_server(app)).streamable_http_app(
        custom_starlette_routes=[Route("/version", version, methods=["GET"])]
    )
    sdk_lifespan = starlette_app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(inner: Starlette) -> AsyncIterator[None]:
        # Decision: GLPI is opened when the server starts and closed (killSession) when it stops.
        # A server that cannot open its session or resolve its entity never starts listening
        # for tool calls: it fails closed and the launcher's /version wait times out.
        async with sdk_lifespan(inner):
            if app.backend is not None:
                try:
                    await app.startup()
                except BackendError as exc:
                    app.log.emit("error", id="startup", line=f"{exc.code}: {exc.reason}")
                    raise RuntimeError(f"startup failed: {exc.code}: {exc.reason}") from None
            try:
                yield
            finally:
                await app.shutdown()

    starlette_app.router.lifespan_context = lifespan
    return starlette_app
