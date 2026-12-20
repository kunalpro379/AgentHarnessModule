"""Agent runtimes: ACP agents over stdio, and the `claude`/`codex` CLI wrappers.

Each agent holds one session for the whole run; a message wakes it with a
new prompt in the same session. Usage/budget accounting lives here too.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import providers
from .permissions import respond
from .sandbox import (ACP, adapter as adapter_of, adapter_env, auth_method,
                      home as adapter_home, session_settings,
                      usage as adapter_usage, write_roots)
from .store import log

HERE = Path(__file__).resolve().parent  # mailbox.py / envlink.py live next to this


def prices(models):
    """$ per token for each model, from OpenRouter's public list. {} if it can't be had.

    Asked by the harness when a run starts (launch may run in a sandbox with no network).
    Only an estimate: real bills can differ (caching, provider routing)."""
    import urllib.request

    if not models:
        return {}
    try:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=5) as answer:
            listing = json.load(answer)["data"]
    except Exception:  # noqa: BLE001 - no prices is fine, we just show tokens
        return {}
    found = {}
    for model in listing:
        if model["id"] in models:
            p = model.get("pricing", {})
            found[model["id"]] = {"prompt": float(p.get("prompt") or 0), "completion": float(p.get("completion") or 0),
                                  "cached": float(p.get("input_cache_read") or p.get("prompt") or 0)}
    return found


def cost(usage, price):
    """Dollars for neural-code's cumulative session usage, at one model's prices."""
    if not usage or not price:
        return 0.0
    cached = usage.get("cached_tokens") or 0
    return ((usage.get("prompt_tokens", 0) - cached) * price["prompt"] + cached * price["cached"]
            + usage.get("completion_tokens", 0) * price["completion"])


def agent_env(keys=False):
    """Our environment minus our own virtualenv (an agent's `python` is the user's, not the
    harness's). For neural-code, also its keys from your own home, since each agent gets an empty one."""
    env_file = Path(os.environ.get("NEURALCODE_HOME", Path.home() / ".agents")).expanduser() / "env"
    from_file = {}
    if keys and env_file.is_file():
        for line in env_file.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                from_file[key.strip()] = value.strip()
    env = {**from_file, **{k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT")}}
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # no __pycache__ litter in the user's project
    ours = sys.prefix  # the environment the harness itself runs in
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if not p.startswith(ours))
    return env


class Agent:
    """One ACP agent over stdio: JSON-RPC, one message per line, both directions.

    A session stays open for the whole run. Each prompt is one turn; between
    turns the agent is idle, and a message wakes it with a new prompt in the
    same session, so it remembers everything.
    """

    def __init__(self, spec, run, db, team):
        self.spec, self.id, self.db, self.team = spec, spec["id"], db, team
        self.status = run / "status.json"  # who is busy: the PostOffice writes it, mailbox.py reads it
        self.run = run
        self.grants = {}  # what it may do, expanded: the post office sets it (enrol); permissions are answered from it
        self.folder = run / "agents" / self.id  # its own, in the run
        self.folder.mkdir(parents=True, exist_ok=True)
        self.cwd = Path(spec["cwd"]) if spec.get("cwd") else self.folder  # the user's project, if it edits it
        self.outbox = self.folder / ".outbox"  # send_message writes here; only the harness reads it
        self.world = None  # the environment's name, if the swarm has one (set by the PostOffice)
        self.relay = self.folder / ".environment"  # its relay (envlink.py) passes requests through here
        (run / "logs").mkdir(exist_ok=True)
        self.stderr = open(run / "logs" / f"{self.id}.stderr", "w")  # noqa: SIM115 - the agent's own complaints
        self.pending = {}  # request id -> future
        self.next_id = 0
        self.line = ""  # text that hasn't reached a newline yet
        self.tokens = 0
        # the post office's view of it
        self.state = "starting"  # or dormant (not started yet) -> idle <-> busy, and finally done or failed
        self.inbox = []  # delivered, not yet shown to the agent
        self.turns = 0
        self.handling = []  # requests (expect_reply) shown to it and not yet settled: it owes replies
        self.may_reply = {}  # message id -> sender: what it may answer this turn, each once
        self.sends = 0  # messages sent in this turn
        # budget: tokens are neural-code's session totals (prompt + completion), across every turn
        self.budget = spec.get("budget_tokens") or 0
        self.price = None  # $ per token, if known
        self.usage = {}
        self.cost = 0.0
        self.warned = self.exhausted = False
        self.cut = ""  # why it was stopped for budget: its own, or the swarm's
        # spawning
        self.parent = spec.get("parent")  # who created it, if it was spawned
        self.children = []  # whom it created
        self.spawned = 0
        self.depth = 0  # how many more generations below it may exist
        self.templates = []  # what it may create agents from (spawn_agent is offered only if any)
        self.on_tokens = lambda: None  # the post office checks the budget on every update

    async def open(self):
        command = [arg.replace("{model}", self.spec["model"]) for arg in self.spec["command"]]
        kind = self.spec.get("adapter") or adapter_of(self.spec["command"])  # recorded at setup (command[0] may be
        # sandbox-exec by now); a run frozen before that was recorded has only neural-code's plain command
        self.kind, self.counted = kind, 0.0
        if kind in ACP:  # its own home in the run; the model is chosen after session/new
            env = adapter_env(agent_env(), adapter_home(self.run, self.id), kind)
        else:
            env = {**agent_env(keys=kind == "neuralcode"), "MODEL": self.spec["model"]}
            if self.spec.get("temperature") is not None:
                env["TEMPERATURE"] = str(self.spec["temperature"])
            if self.spec.get("effort"):
                env["REASONING_EFFORT"] = self.spec["effort"]
        saved = providers.keys(kind)  # what you saved for it wins over what's in the environment...
        if saved:  # ...including the variables its program would prefer to the saved one
            env = {k: v for k, v in env.items() if k not in ("CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN")} | saved
        self.proc = await asyncio.create_subprocess_exec(
            *command, cwd=self.cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
            limit=16 * 1024 * 1024,  # one JSON message per line, and tool output can be big
        )
        self.reader = asyncio.create_task(self.read())
        started = await self.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        if kind == "codex-acp":  # it must be told which login to use; ours is the key in the environment
            login = auth_method(started.get("authMethods"), env)
            if not login:
                raise RuntimeError("codex-acp needs OPENAI_API_KEY: run `agentverse-swarm providers add codex-acp`")
            await self.request("authenticate", {"methodId": login})
        mailbox = {"name": "swarm", "command": sys.executable, "env": [], "args": [
            str(HERE / "mailbox.py"), "--me", self.id, "--outbox", str(self.outbox), "--team", ",".join(self.team),
            "--status", str(self.status)] + (["--templates", ",".join(self.templates)] if self.templates else [])}
        servers = [mailbox] + ([{"name": self.world, "command": sys.executable, "env": [], "args": self.world_args()}]
                               if self.world else [])
        session = await self.request("session/new", {"cwd": str(self.cwd), "mcpServers": servers})
        self.session = session["sessionId"]
        if kind in ACP:  # never run some other model than the one asked for
            for method, params in session_settings(kind, session, self.spec["model"], self.spec.get("effort")):
                await self.request(method, params)

    async def prompt(self, text):
        result = await self.request("session/prompt", {
            "sessionId": self.session, "prompt": [{"type": "text", "text": text}]})
        self.flush()
        self.count_tokens(every=0)  # the turn's last call is in the logs now
        return result

    def count_tokens(self, every=2.0):
        """Claude Code and Codex don't report usage over ACP: read it from the logs in their home,
        at most every few seconds while they work, so the budget still holds mid-turn."""
        if getattr(self, "kind", None) not in ACP or time.monotonic() - self.counted < every:
            return
        self.counted = time.monotonic()
        session = adapter_usage(self.kind, adapter_home(self.run, self.id))
        tokens = session["prompt_tokens"] + session["completion_tokens"]
        if tokens == self.tokens:
            return
        self.tokens, self.usage = tokens, session
        self.cost = cost(session, self.price) if self.price else self.cost
        log(self.db, self.id, "usage", used=None, session=session, cost=round(self.cost, 6))
        self.on_tokens()

    async def close(self):
        if getattr(self, "proc", None) and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except TimeoutError:
                self.proc.kill()

    def send(self, message):
        self.proc.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())

    async def request(self, method, params):
        self.next_id += 1
        future = asyncio.get_running_loop().create_future()
        self.pending[self.next_id] = future
        self.send({"id": self.next_id, "method": method, "params": params})
        return await future

    async def read(self):
        try:
            await self.read_lines()
        finally:  # however reading ends, nobody waits forever for an answer
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(RuntimeError("agent exited"))
            self.pending.clear()

    async def read_lines(self):
        async for raw in self.proc.stdout:
            message = json.loads(raw)
            if "method" not in message:  # an answer to one of our requests
                future = self.pending.pop(message["id"], None)
                if future is None or future.done():
                    continue  # nobody is waiting any more (the turn was cancelled)
                if "error" in message:
                    future.set_exception(RuntimeError(message["error"].get("message")))
                else:
                    future.set_result(message["result"])
            elif message["method"] == "session/update":
                self.on_update(message["params"]["update"])
            elif message["method"] == "session/request_permission":
                # Answered from its grants: see permissions.py. Anything unclear is a no.
                self.flush()
                # roots: the same folders its OS sandbox lets it write
                roots = write_roots(self.run, self.id, self.grants.get("write", []), self.spec.get("cwd"))
                result, what = respond(message["params"], self.cwd, roots, self.grants.get("network", False), self.world)
                log(self.db, self.id, "permission", **what)
                self.send({"id": message["id"], "result": result})

    def on_update(self, update):
        kind = update["sessionUpdate"]
        if kind == "agent_message_chunk":
            # Agents may send a word at a time. Log whole lines, so agents
            # writing at the same time don't get mixed up mid-line.
            self.line += update["content"].get("text", "")
            *done, self.line = self.line.split("\n")
            for text in done:
                log(self.db, self.id, "text", text=text)
            return
        self.flush()
        if kind == "tool_call":
            log(self.db, self.id, "tool_call", call=update.get("toolCallId"), title=update.get("title"),
                kind=update.get("kind"), input=update.get("rawInput"))
        elif kind == "tool_call_update" and update.get("status") in ("completed", "failed"):
            log(self.db, self.id, "tool_result", call=update.get("toolCallId"), status=update["status"],
                output=str(update.get("rawOutput") or "")[:2000])
        if kind in ("tool_call", "tool_call_update"):
            self.count_tokens()
        if kind == "usage_update":
            meta = update.get("_meta", {}).get("neuralcode", {})
            session = meta.get("session_usage") or {}
            self.tokens = (session.get("prompt_tokens") or 0) + (session.get("completion_tokens") or 0) or self.tokens
            self.usage, self.cost = session or self.usage, cost(session, self.price) if session else self.cost
            log(self.db, self.id, "usage", used=update.get("used"), session=meta.get("session_usage"),
                cost=round(self.cost, 6))
            self.on_tokens()

    def world_args(self):
        return [str(HERE / "envlink.py"), "--name", self.world, "--dir", str(self.relay)]

    def flush(self):
        if self.line.strip():
            log(self.db, self.id, "text", text=self.line)
        self.line = ""

    def cancel(self):
        """Stop the turn it is in (the post office kills it after a grace period if it doesn't)."""
        self.send({"method": "session/cancel", "params": {"sessionId": self.session}})


# The `claude` CLI's built-in tools a swarm agent needs. Its scheduling and notification tools
# (CronCreate, ScheduleWakeup, ...) would live only inside one turn and silently never fire.
CLAUDE_TOOLS = "Bash,Read,Edit,Write,Grep,Glob,WebFetch,WebSearch,TodoWrite,Task"


class ClaudeAgent(Agent):
    """The `claude` CLI itself, on your own login: one `claude -p` per turn, stream-json in and out.

    The first turn starts the session with --session-id, later ones --resume it, so it remembers
    everything. Each turn is one user message on stdin; it ends at the `result` event, and closing
    stdin lets claude exit. Its permission questions go to the mailbox's `approve` tool
    (--permission-prompt-tool), which answers from the agent's grants. Usage comes with every
    model call, so the budget holds mid-turn, and the result says what the turn cost."""

    async def open(self):
        self.kind, self.session, self.started, self.seen = "claude", str(uuid.uuid4()), False, set()
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        self.decisions = self.folder / ".permissions.jsonl"  # the mailbox's approve answers, to log
        self.decided = 0
        roots = write_roots(self.run, self.id, self.grants.get("write", []), self.spec.get("cwd"))
        mailbox = {"command": sys.executable, "args": [
            str(HERE / "mailbox.py"), "--me", self.id, "--outbox", str(self.outbox), "--team", ",".join(self.team),
            "--status", str(self.status), "--roots", os.pathsep.join(map(str, roots)), "--cwd", str(self.cwd)]
            + (["--network"] if self.grants.get("network") else [])
            + (["--templates", ",".join(self.templates)] if self.templates else [])}
        servers = {"swarm": mailbox}
        if self.world:
            servers[self.world] = {"command": sys.executable, "args": self.world_args()}
        self.mcp = json.dumps({"mcpServers": servers})

    async def prompt(self, text):
        args = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--model", self.spec["model"], "--tools", CLAUDE_TOOLS,
                "--setting-sources", "project,local",  # the project's settings, not your own
                "--mcp-config", self.mcp, "--strict-mcp-config",
                "--allowedTools", "mcp__swarm__send_message,mcp__swarm__spawn_agent"
                + (f",mcp__{self.world}" if self.world else ""),  # every tool of the environment
                "--permission-mode", "default", "--permission-prompt-tool", "mcp__swarm__approve",
                "--resume" if self.started else "--session-id", self.session]
        if self.spec.get("effort"):
            args += ["--effort", self.spec["effort"]]
        # Your subscription, not an API key: claude -p would always prefer a key it finds. And
        # nothing of a Claude Code session the supervisor was started from.
        env = {k: v for k, v in agent_env().items()
               if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") and not k.startswith("CLAUDE_CODE_")}
        env |= adapter_env({}, adapter_home(self.run, self.id), "claude")
        self.proc = await asyncio.create_subprocess_exec(
            *self.spec["command"], *args, cwd=self.cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr, limit=16 * 1024 * 1024)
        self.started = True
        self.proc.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": text},
                                           "parent_tool_use_id": None}) + "\n").encode())
        await self.proc.stdin.drain()
        result = None
        async for raw in self.proc.stdout:
            event = json.loads(raw)
            self.on_event(event)
            if event.get("type") == "result":
                result = event
                self.proc.stdin.close()  # the turn is over: claude exits
        await self.proc.wait()
        self.flush()
        self.log_decisions()
        if result is None:
            raise RuntimeError(f"claude exited ({self.proc.returncode}) without finishing the turn")
        if result.get("is_error"):
            raise RuntimeError(result.get("result") or "; ".join(result.get("errors") or []) or result.get("subtype"))
        return {"stopReason": result.get("stop_reason") or "end_turn"}

    def on_event(self, event):
        self.log_decisions()
        kind = event.get("type")
        if kind == "assistant":
            message = event.get("message") or {}
            for block in message.get("content") or []:
                if block.get("type") == "text":
                    for line in block.get("text", "").splitlines():
                        log(self.db, self.id, "text", text=line)
                elif block.get("type") == "tool_use":
                    log(self.db, self.id, "tool_call", call=block.get("id"), title=block.get("name"), kind=None,
                        input=block.get("input"))
            self.count(message)
        elif kind == "user":
            content = (event.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result":
                    output = block.get("content")
                    if isinstance(output, list):
                        output = "\n".join(part.get("text", "") for part in output if isinstance(part, dict))
                    log(self.db, self.id, "tool_result", call=block.get("tool_use_id"),
                        status="failed" if block.get("is_error") else "completed", output=str(output or "")[:2000])
        elif kind == "result":
            self.cost += event.get("total_cost_usd") or 0
            log(self.db, self.id, "usage", used=None, session=self.usage, cost=round(self.cost, 6))

    def count(self, message):
        """One model call's usage. A call's content blocks come as separate events that repeat its
        usage, so each message id counts once."""
        use = message.get("usage")
        if not use or message.get("id") in self.seen:
            return
        self.seen.add(message.get("id"))
        cached = use.get("cache_read_input_tokens") or 0
        self.usage["prompt_tokens"] += (use.get("input_tokens") or 0) + (use.get("cache_creation_input_tokens") or 0) + cached
        self.usage["cached_tokens"] += cached
        self.usage["completion_tokens"] += use.get("output_tokens") or 0
        self.tokens = self.usage["prompt_tokens"] + self.usage["completion_tokens"]
        log(self.db, self.id, "usage", used=None, session=dict(self.usage), cost=round(self.cost, 6))
        self.on_tokens()

    def log_decisions(self):
        """The mailbox's answers to its permission questions, as permission events."""
        try:
            lines = self.decisions.read_text().splitlines()
        except OSError:
            return
        for line in lines[self.decided:]:
            try:
                what = json.loads(line)
            except ValueError:
                break  # still being written
            self.decided += 1
            what.pop("input", None)
            log(self.db, self.id, "permission", **what)

    def cancel(self):
        if getattr(self, "proc", None) and self.proc.returncode is None:
            self.proc.terminate()

    async def close(self):
        if getattr(self, "proc", None) and self.proc.returncode is None:
            self.proc.kill()


class CodexAgent(ClaudeAgent):
    """The `codex` CLI itself, on your own ChatGPT login: one `codex exec --json` per turn.

    The first turn starts a thread, later ones `exec resume` it. Codex's own sandbox can't nest
    inside ours, so it runs with none and never asks (our sandbox-exec is the fence: it writes
    only its grants and ~/.codex). Your Codex config is ignored, so none of your MCP servers or
    hooks come along: only the swarm's mailbox. Usage arrives at the end of each turn; on a
    subscription it costs no money."""

    async def open(self):
        await super().open()
        self.kind, self.session = "codex", None
        self.mailbox = []  # the mailbox, and the environment's relay if there is one
        for name, server in json.loads(self.mcp)["mcpServers"].items():
            self.mailbox += ["-c", f"mcp_servers.{name}.command={json.dumps(server['command'])}",
                             "-c", f"mcp_servers.{name}.args={json.dumps(server['args'])}",
                             "-c", f"mcp_servers.{name}.default_tools_approval_mode=\"approve\""]

    async def prompt(self, text):
        args = ["exec", "--json", "--skip-git-repo-check", "--ignore-user-config", "-m", self.spec["model"],
                "-s", "danger-full-access", "-c", "approval_policy=\"never\"", *self.mailbox]
        if self.spec.get("effort"):
            args += ["-c", f"model_reasoning_effort=\"{self.spec['effort']}\""]
        args += ["resume", self.session, text] if self.session else [text]
        env = {k: v for k, v in agent_env().items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_HOME")}
        env |= adapter_env({}, adapter_home(self.run, self.id), "codex")
        self.proc = await asyncio.create_subprocess_exec(
            *self.spec["command"], *args, cwd=self.cwd, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=self.stderr, limit=16 * 1024 * 1024)
        done, failed = False, None
        async for raw in self.proc.stdout:
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "thread.started":
                self.session = event.get("thread_id")
            elif kind == "item.started" or kind == "item.completed":
                self.on_item(kind, event.get("item") or {})
            elif kind == "turn.completed":
                done = True
                self.count_turn(event.get("usage") or {})
            elif kind in ("turn.failed", "error"):
                failed = (event.get("error") or {}).get("message") or event.get("message") or kind
        await self.proc.wait()
        self.flush()
        if failed and not done:
            raise RuntimeError(failed)
        if not done:
            raise RuntimeError(f"codex exited ({self.proc.returncode}) without finishing the turn")
        return {"stopReason": "end_turn"}

    def on_item(self, kind, item):
        what = item.get("type")
        if what == "agent_message" and kind == "item.completed":
            for line in (item.get("text") or "").splitlines():
                log(self.db, self.id, "text", text=line)
        elif what in ("reasoning", "error") or what == "agent_message":
            return
        elif kind == "item.started" or item.get("id") not in self.seen:
            self.seen.add(item.get("id"))
            title = item.get("command") or (f"{item.get('server')}.{item.get('tool')}" if item.get("tool") else what)
            log(self.db, self.id, "tool_call", call=item.get("id"), title=title, kind=what,
                input=item.get("arguments") or item.get("changes") or item.get("query"))
        if kind == "item.completed" and what not in ("agent_message", "reasoning", "error"):
            output = item.get("aggregated_output") or item.get("result") or item.get("error") or ""
            log(self.db, self.id, "tool_result", call=item.get("id"),
                status="failed" if item.get("status") == "failed" or (item.get("exit_code") or 0) != 0 else "completed",
                output=str(output)[:2000])

    def count_turn(self, use):
        cached = use.get("cached_input_tokens") or 0
        self.usage["prompt_tokens"] += use.get("input_tokens") or 0
        self.usage["cached_tokens"] += cached
        self.usage["completion_tokens"] += (use.get("output_tokens") or 0) + (use.get("reasoning_output_tokens") or 0)
        self.tokens = self.usage["prompt_tokens"] + self.usage["completion_tokens"]
        log(self.db, self.id, "usage", used=None, session=dict(self.usage), cost=0.0)
        self.on_tokens()


def agent_for(spec):
    """The class that drives an agent: the `claude` or `codex` CLI, or an ACP agent."""
    return {"claude": ClaudeAgent, "codex": CodexAgent}.get(spec.get("adapter"), Agent)
