from __future__ import annotations

import itertools
import json
import re
import time
from pathlib import Path

from Agents.Agents.AgentConfig import AgentConfig
from Agents.Agents.InvocationContext import Limits as InvocationLimits, create_invocation_context
from Agents.Agents.AgentResult import AgentResult
from Agents.Agents.AgentState import AgentState
from Agents.ContextMgmt.Builder import Context, ContextBuilder, repo_section
from Agents.ContextMgmt.Compaction import extractive_summary, plan_compaction
from Agents.ContextMgmt.Truncation import truncate_output
from Agents.HITL.Permission import Risk
from Agents.HITL.Policy import PermissionPolicy, console_approver, deny_all
from Agents.Injections.EnvironmentContext import environment_section
from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Memory.ProjectMemory import ProjectMemory, memory_section
from Agents.Memory.RunMemory import RunMemory
from Agents.Planning.Plan import Plan
from Agents.Sandbox.Process import Limits
from Agents.Sandbox.Sandbox import Sandbox
from Agents.Services.Tracing import Tracer
from Agents.Storage.EventLog import EventLog
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.FilesystemTools import FileTracker
from Agents.Tools.Registry import ToolRegistry, format_call_errors
from Agents.Tools.Toolset import coding_tools
from Agents.Types.Messages import Message, ModelError, ModelResponse, ToolCall

_RISK_BY_NAME = {r.name.lower(): r for r in Risk}

# Mid-work narration patterns — model says "let me / I'll / next I" but emits
# no tool call. Treated as premature-final, not a real answer.
_PREMATURE_INTENT_RE = re.compile(
    r"\b(let me|i'?ll\b|i will\b|i'?m going to|now,? i'?ll|next,? i'?ll|"
    r"first,? i'?ll|then,? i'?ll|let'?s\b)", re.I)
_PREMATURE_CLOSING_RE = re.compile(
    r"let me know|feel free to|if you (need|want|have)", re.I)
_PREMATURE_MAX_NUDGES = 3


class Harness:
    def __init__(self, model: ModelProvider, workspace: str | Path,
                 config: AgentConfig | None = None,
                 tools: ToolRegistry | None = None,
                 sandbox: Sandbox | None = None,
                 policy: PermissionPolicy | None = None,
                 builder: ContextBuilder | None = None,
                 log: EventLog | None = None,
                 tracer: Tracer | None = None,
                 summarizer=None,
                 agent_memory=None,
                 background_engine=None,
                 background_owner=None):
        self.model = model
        self.workspace = Path(workspace).resolve()
        self.config = config or AgentConfig()
        self.sandbox = sandbox or self._make_sandbox()
        self.tools = tools or coding_tools(
            self.config.preset, getattr(self.config, "tools_config", None))
        from Agents.HITL.Policy import (PermissionPolicy, deny_all,
                                             make_console_approver, PermissionStore)
        from Agents.HITL.CedarPolicy import load_authorization_policies
        from Agents.Paths import state_dir
        approver = deny_all
        if self.config.interactive:
            store = PermissionStore(state_dir(self.workspace) / "permissions.json")
            approver = make_console_approver(store)
        cedar_policies = load_authorization_policies(self.workspace)
        ivspec = getattr(self.config, "interventions", None)
        if ivspec is not None:
            from Agents.HITL.Interventions import resolve_interventions
            iv = resolve_interventions(
                ivspec, approver=approver, model=self.model,
                cedar_dir=state_dir(self.workspace))
            cedar_policies = list(cedar_policies) + list(iv.get("policies") or [])
            if iv.get("mode") == "off":
                approver = lambda *a, **k: True
            elif iv.get("approver") is not None:
                approver = iv["approver"]
        self.policy = policy or PermissionPolicy(
            auto_approve=_RISK_BY_NAME.get(self.config.auto_approve, Risk.WORKSPACE_WRITE),
            approver=approver,
            deny_above=_RISK_BY_NAME.get(self.config.deny_above, Risk.DANGEROUS),
            policies=cedar_policies)
        self.log = log or EventLog()
        self.tracer = tracer or Tracer()
        from Agents.Telemetry import MetricsCollector
        self.metrics = MetricsCollector()
        from Agents.Agents.Metadata import metadata_for
        self.metadata = metadata_for(self)
        from Agents.Hooks.Registry import HookRegistry
        self.hooks = HookRegistry()
        for provider in (getattr(self.config, "hooks", None) or ()):
            try:
                self.hooks.register_provider(provider)
            except Exception:
                continue
        from Agents.Middleware import from_config as _mw_from_config
        self.middleware = _mw_from_config(
            getattr(self.config, "middleware", None))
        self._invocation_state: dict = {}
        self.summarizer = summarizer or extractive_summary
        self.state = AgentState(workspace=self.workspace)
        self.state.plan = Plan()
        from Agents.Paths import sessions_dir, state_dir
        mem_dir = state_dir(self.workspace) / "memory"
        self.memory = ProjectMemory(mem_dir / "facts.json")
        self.run_memory = RunMemory(mem_dir / "runs.jsonl")
        self.state.memory = self.memory
        self.state.run_memory = self.run_memory
        from Agents.Memory.Stores.Manager import MemoryStoreManager
        self.state.memory_stores = MemoryStoreManager(mem_dir)
        from Agents.ContextMgmt.Presets import ContextManager
        from Agents.ContextMgmt.Stash import Stash
        self.context_manager = ContextManager.from_strategy(
            getattr(self.config, "context_manager", None))
        self.stash = Stash(sessions_dir(self.workspace) / "contexts",
                           namespace="main") if self.context_manager else None
        lim_cfg = getattr(self.config, "invocation_limits", None) or {}
        self.invocation = create_invocation_context(InvocationLimits(
            max_turns=lim_cfg.get("max_turns") or self.config.max_steps,
            max_prompt_tokens=lim_cfg.get("max_prompt_tokens"),
            max_completion_tokens=lim_cfg.get("max_completion_tokens"),
            max_total_tokens=lim_cfg.get("max_total_tokens"),
        ))
        self.history: list[tuple[int, Message]] = []
        from Agents.Skills.SkillTools import register_skill_tools, skills_section
        if builder is None:
            sections = {"repo": repo_section(),
                        "environment": environment_section,
                        "memory": memory_section(self.memory, self.run_memory),
                        "skills": skills_section}
            builder = ContextBuilder(sections=sections)
        self.builder = builder
        system_prompt = str(getattr(self.config, "system_prompt", "") or "").strip()
        if system_prompt:
            self.builder.instructions = "\n\n".join(
                part for part in (self.builder.instructions, system_prompt) if part
            )
        from Agents.Memory.MemoryTools import register_memory_tools
        register_memory_tools(self.tools)
        register_skill_tools(self.tools)
        if self.config.allow_delegate:
            from Agents.Tools.Vended import register_vended_tools
            event_emitter = getattr(self.config, "event_emitter", None)
            register_vended_tools(
                self.tools, self, event_emitter=event_emitter,
                multi_agent=getattr(self.config, "multi_agent", True))
        self.memory_bridge = None
        if agent_memory is not None or self.config.memory:
            from Agents.Memory.AgentMemory import AgentMemory
            from Agents.Memory.Integration.MemoryBridge import MemoryBridge
            store = self.config.memory_path or str(
                MemoryBridge.default_store_path(
                    self.workspace, self.config.subagent_id or ""))
            mem_sid = self.config.memory_session_id or None
            mem_aid = self.config.subagent_id or None
            mem = agent_memory or (
                AgentMemory.load(store, session_id=mem_sid, agent_id=mem_aid)
                if Path(store).exists()
                else AgentMemory(
                    vector_index=str(Path(store).resolve().parent / "vector_index"),
                    session_id=mem_sid, agent_id=mem_aid))
            self.memory_bridge = MemoryBridge.attach(self, mem, store_path=store)
        jail = None
        _jail_root = str(getattr(self.config, "jail_root", "") or "")
        if _jail_root:
            from pathlib import Path as _P
            jail = _P(_jail_root).resolve()
        self.ctx = ToolContext(workspace=self.workspace, sandbox=self.sandbox,
                               files=FileTracker(), state=self.state, jail=jail)
        self.background = None
        if getattr(self.config, "background_tasks", True):
            from Agents.BackgroundWorkers import BackgroundTaskManager, TaskEngine
            engine = background_engine or TaskEngine(
                max_concurrency=getattr(self.config, "background_max_concurrency", 4),
                timeout=getattr(self.config, "background_timeout", float("inf")),
            )
            self.background = BackgroundTaskManager(
                self,
                engine=engine,
                agentic=getattr(self.config, "background_agentic", True),
                always=tuple(getattr(self.config, "background_always", ()) or ()),
                never=tuple(getattr(self.config, "background_never", ()) or ()),
                depth=getattr(self.config, "background_depth", 0),
                max_depth=getattr(self.config, "background_max_depth", 3),
                agent_max_steps=getattr(self.config, "background_agent_max_steps", 40),
                owner=background_owner,
            )
            self.background.register_tools(self.tools)
        self._call_count = 0
        self._call_seq = 0

    def as_tool(
        self,
        *,
        name: str = "subagent",
        description: str = "",
        preserve_context: bool = False,
        delegate: bool = False,
    ):
        from Agents.MultiAgents.AgentTool import AgentAsTool

        return AgentAsTool(
            self,
            name=name,
            description=description,
            preserve_context=preserve_context,
            delegate=delegate,
        )

    def _emit(self, event_type: str, data: dict) -> None:
        """Emits real-time agent execution events to AgentDashboard via config.event_emitter."""
        if event_type == "multiagent_event":
            try:
                safe = {k: v for k, v in data.items()
                        if v is None or isinstance(v, (str, int, float, bool))}
                self.log.append("MultiAgent", getattr(self.state, "step", 0), **safe)
            except Exception:
                pass
        if getattr(self.config, "is_subagent", False) and event_type in (
            "task_start", "sandbox_status", "checklist_update", "final", "done"
        ):
            return
        payload = data
        if getattr(self.config, "is_subagent", False) and isinstance(data, dict):
            payload = dict(data)
            payload.setdefault("is_subagent", True)
            if getattr(self.config, "subagent_id", ""):
                payload.setdefault("subagent_id", self.config.subagent_id)
            if getattr(self.config, "subagent_role", ""):
                payload.setdefault("subagent_role", self.config.subagent_role)
        emitter = getattr(self.config, "event_emitter", None)
        if emitter and callable(emitter):
            try:
                emitter(event_type, payload)
            except Exception:
                pass

    def _limits(self) -> Limits:
        return Limits()

    def _make_sandbox(self) -> Sandbox:
        limits = self._limits()
        kind = self.config.sandbox
        if kind == "docker":
            from Agents.Sandbox.Sandbox import DockerSandbox
            return DockerSandbox(self.workspace, image=self.config.sandbox_image,
                                 limits=limits)
        if kind == "local":
            from Agents.Sandbox.Sandbox import LocalSandbox
            return LocalSandbox(self.workspace, limits=limits,
                                copy_to_temp=self.config.sandbox_copy)
        from Agents.Sandbox.Sandbox import SandboxRegistry
        opts = dict(getattr(self.config, "sandbox_options", None) or {})
        opts.setdefault("limits", limits)
        return SandboxRegistry.create(kind, self.workspace, **opts)

    def _append_message(self, seq: int, msg: Message) -> None:
        self.history.append((seq, msg))
        try:
            from Agents.Hooks.Events import MessageAddedEvent
            self.hooks.dispatch(MessageAddedEvent(agent=self, message=msg))
        except Exception:
            pass

    def _build_context(self, step: int) -> Context:
        messages = [m for _, m in self.history]
        schemas = self.background.transform_schemas(self.tools.schemas()) if self.background else self.tools.schemas()
        context = self.builder.build(self.state, messages, schemas)
        if context.tokens <= self.config.context_budget:
            return context
        target = int(self.config.context_budget * self.config.compact_to)
        plan = after = None
        for keep in range(self.config.keep_recent_turns, 0, -1):
            plan = plan_compaction(messages, keep, self.summarizer)
            if plan is None:
                continue
            summary_msg = Message("user", plan.summary)
            after = self.builder.build(self.state, [summary_msg] + messages[plan.cut:], schemas)
            if after.tokens <= target:
                break
        if plan is None or after is None:
            final = context
        else:
            kept_from = self.history[plan.cut][0]
            ev = self.log.append("Compaction", step, summary=plan.summary,
                                 kept_from_seq=kept_from, dropped_messages=plan.dropped,
                                 tokens_before=context.tokens, tokens_after=after.tokens)
            self.history = [(ev.seq, summary_msg)] + self.history[plan.cut:]
            final = after
        if self.context_manager is not None and final.tokens > self.config.context_budget:
            from Agents.ContextMgmt.Tokens import count_message_tokens
            reduced, applied = self.context_manager.reduce(
                final.messages[1:], stash=self.stash)
            if applied:
                final.messages = final.messages[:1] + reduced
                final.breakdown["history"] = count_message_tokens(reduced)
                self.log.append("ContextOffload", step, strategies=applied,
                                tokens_after=final.tokens)
        return final

    def _call_model(self, context: Context, step: int) -> ModelResponse:
        self._call_count += 1
        conv = getattr(self.config, "conversation_manager", None)
        messages = conv.apply(context.messages) if conv is not None else context.messages
        tools = context.tools
        try:
            from Agents.Middleware.Stages import InvokeModelContext
            mctx = InvokeModelContext(
                agent=self, messages=list(messages), tools=list(tools or []),
                model=self.model, step=step,
                invocation_state=self._invocation_state)
            mctx = self.middleware.apply_input("invoke_model", mctx)
            messages, tools = mctx.messages, mctx.tools
            from Agents.Hooks.Events import BeforeModelCallEvent
            self.hooks.dispatch(BeforeModelCallEvent(
                agent=self, messages=messages, tools=tools, step=step))
        except Exception:
            pass
        model_t0 = time.perf_counter()
        with self.tracer.span("model", getattr(self.model, "name", "model"), step) as span:
            def call():
                return self.model.complete(messages, tools)
            try:
                resp = with_retries(call, max_retries=self.config.model_retries)
                if getattr(resp, "usage", None):
                    self.invocation._record_usage(
                        resp.usage.prompt_tokens, resp.usage.completion_tokens)
            except ModelError:
                raise
            except Exception as e:
                raise ModelError(str(e)) from e
            span.extra["usage"] = {"prompt": resp.usage.prompt_tokens,
                                   "completion": resp.usage.completion_tokens}
            span.extra["context"] = context.breakdown
            try:
                from Agents.Hooks.Events import AfterModelCallEvent
                self.hooks.dispatch(AfterModelCallEvent(
                    agent=self, response=resp, step=step))
            except Exception:
                pass
            self.metrics.counter("model_calls").add()
            self.metrics.histogram("model_latency_s").record(
                time.perf_counter() - model_t0)
            self.metrics.counter("prompt_tokens").add(resp.usage.prompt_tokens)
            self.metrics.counter("completion_tokens").add(resp.usage.completion_tokens)
            span.ok = not resp.parse_errors
            return resp

    def _truncate_observation(self, content: str) -> str:
        trunc = truncate_output(content, max_lines=self.config.max_observation_lines)
        return trunc.text

    def _display_command(self, call: ToolCall) -> str:
        args = call.arguments or {}
        if call.name in ("read_file", "view_file", "read"):
            file_name = Path(str(args.get("path", "file"))).name
            line_str = f"#L{args.get('line', '')}" if args.get("line") else ""
            self._emit("file_read", {"action": "Read", "file": file_name, "line": line_str})
            return f"read {file_name} {line_str}".strip()
        try:
            from Agents.MCP.Meta import meta_for_tool
            mmeta = meta_for_tool(call.name)
        except Exception:
            mmeta = None
        if mmeta:
            tool = str(mmeta.get("tool") or call.name)
            tp = str(mmeta.get("tool_prefix") or "")
            verb = tool[len(tp):] if tp and tool.startswith(tp) else tool
            target = ""
            for key in ("url", "selector", "text", "key", "command",
                        "file_path", "path", "output_path", "sheet_name",
                        "script"):
                if args.get(key):
                    target = str(args[key])
                    break
            label = str(mmeta.get("label") or "mcp")
            return f"{label} {verb} {target}".strip()
        if call.name in ("run_command", "bash", "execute_command", "sh"):
            return args.get("command") or "shell"
        return args.get("command") or f"{call.name} {args.get('path', '')}".strip()

    def _record_tool_result(
        self,
        call: ToolCall,
        out: ToolOutput,
        step: int,
        display_cmd: str,
        status_override: str = "",
        extra_fields: dict | None = None,
    ) -> None:
        content = out.content if isinstance(out, ToolOutput) else str(out)
        is_error = out.is_error if isinstance(out, ToolOutput) else False
        key = "consecutive_tool_errors"
        self.state.extra[key] = (self.state.extra.get(key, 0) + 1) if is_error else 0
        ev = self.log.append("ToolResult", step, id=call.id, name=call.name,
                            content=content, is_error=is_error)
        self._append_message(ev.seq, Message("tool", content,
                                             tool_call_id=call.id, name=call.name))
        payload = {
            "command": display_cmd,
            "tool": call.name,
            "call_id": call.id,
            "cwd": f"...\\{self.workspace.name}",
            "output": content[:3000],
            "status": status_override or ("Error" if is_error else "Done"),
            "sandbox": getattr(self.sandbox, "name", "local"),
        }
        if extra_fields:
            payload.update(extra_fields)
        self._emit("command_exec", payload)
        self._maybe_antibot_nudge(content, step, call.name)

    _ANTIBOT_RE = re.compile(
        r"captcha|verify you are human|are you a robot|unusual traffic|"
        r"access denied|press (?:&|and) hold|cf-chl|datadome|perimeterx|"
        r"px-captcha|arkose|funcaptcha|attention required|bot detection|"
        r"suspicious activity", re.I)

    def _maybe_antibot_nudge(self, content: str, step: int, tool_name: str) -> None:
        if not content or not self._ANTIBOT_RE.search(content[:8000]):
            return
        if self.state.extra.get("antibot_nudged"):
            return
        self.state.extra["antibot_nudged"] = True
        nudge = (
            "Anti-bot challenge detected in the page/tool output. Do NOT keep "
            "retrying the same action. Instead: (1) slow down — add human-like "
            "pauses between actions, (2) scroll the page and move through it "
            "naturally before clicking, (3) reuse the same browser session and "
            "cookies, avoid parallel rapid calls, (4) if a CAPTCHA appears, "
            "pause automation and ask the user to solve it manually, then "
            "continue — do not attempt to bypass it yourself. If the site "
            "keeps blocking, switch strategy (different endpoint, API, or "
            "report the blocker to the user)."
        )
        ev = self.log.append("UserMessage", step, content=nudge, kind="feedback")
        self._append_message(ev.seq, Message("user", nudge))

    def _run_tool(self, call: ToolCall, step: int) -> bool:
        if self.background is not None:
            routed = self.background.route(call, step)
            if routed is not None:
                display_cmd = self._display_command(call)
                data = routed.data if isinstance(routed, ToolOutput) else {}
                task_id = str((data or {}).get("task_id") or "")
                is_err = bool(getattr(routed, "is_error", False))
                self.log.append("ToolCall", step, id=call.id, name=call.name,
                                arguments=call.arguments)
                self._record_tool_result(
                    call,
                    routed,
                    step,
                    display_cmd,
                    status_override="Error" if is_err else "Queued (Background)",
                    extra_fields={"background": True, "task_id": task_id},
                )
                return False
        self.log.append("ToolCall", step, id=call.id, name=call.name, arguments=call.arguments)
        args = call.arguments or {}

        if call.name == "update_plan":
            items = args.get("items")
            if isinstance(items, str):
                lines = [ln.strip() for ln in items.splitlines() if ln.strip()]
                if not lines:
                    lines = [items.strip()]
                # a single line may pack several "[ ] step" markers
                expanded: list[str] = []
                for ln in lines:
                    parts = [p.strip() for p in re.split(
                        r"(?=\[(?: |x|X|>|-|!)\])", ln) if p.strip()]
                    expanded.extend(parts or [ln])
                items = expanded
                args["items"] = items
            elif items is not None and not isinstance(items, list):
                items = [str(items)]
                args["items"] = items
            items = items or []
            if len(items) > 40:
                items = items[:40]
                args["items"] = items
            focus_arg = str(args.get("focus") or "").strip()
            steps = []
            for i, raw in enumerate(items):
                raw_str = str(raw).strip()
                st = "pending"
                title = raw_str
                if raw_str.startswith("[x]") or raw_str.startswith("[X]") or raw_str.startswith("✔") or raw_str.startswith("✓"):
                    st = "done"
                    title = re.sub(r"^(\[[xX]\]|[✔✓])\s*", "", raw_str).strip()
                elif raw_str.startswith("[>]") or raw_str.startswith(">") or raw_str.startswith("::") or raw_str.startswith("⠿"):
                    st = "in_progress"
                    title = re.sub(r"^(\[>\]|[>::⠿])\s*", "", raw_str).strip()
                elif raw_str.startswith("[-]"):
                    st = "skipped"
                    title = re.sub(r"^(\[-\])\s*", "", raw_str).strip()
                elif raw_str.startswith("[!]"):
                    st = "failed"
                    title = re.sub(r"^(\[!\])\s*", "", raw_str).strip()
                elif raw_str.startswith("[ ]"):
                    st = "pending"
                    title = re.sub(r"^(\[ \])\s*", "", raw_str).strip()
                steps.append({"id": f"step_{i+1}", "title": title, "status": st})

            focus = focus_arg or next((s["title"] for s in steps if s["status"] == "in_progress"), "")
            if not focus and steps:
                focus = steps[0]["title"]

            elapsed_sec = int(time.time() - getattr(self, "_start_time", time.time()))
            mins = elapsed_sec // 60
            secs = elapsed_sec % 60
            elapsed_str = f"{mins}m {secs:02d}s"

            out = self.tools.execute(call, self.ctx)
            content = out.content if isinstance(out, ToolOutput) else str(out)
            is_err = bool(getattr(out, "is_error", False))
            if not is_err:
                if self.state.plan is not None and self.state.plan.steps:
                    payload = self.state.plan.to_payload(elapsed=elapsed_str)
                    if focus_arg:
                        payload["focus"] = focus_arg
                else:
                    payload = {
                        "steps": steps,
                        "focus": focus,
                        "elapsed": elapsed_str,
                        "total": len(steps),
                        "completed": sum(1 for s in steps if s["status"] == "done"),
                    }
                self._emit("checklist_update", payload)
            ev = self.log.append("ToolResult", step, id=call.id, name=call.name,
                                content=content, is_error=is_err)
            self._append_message(ev.seq, Message("tool", content, tool_call_id=call.id, name=call.name))
            # Close the UI step (otherwise its spinner and timer run until the whole turn ends).
            self._emit("command_exec", {
                "command": "update_plan", "tool": call.name, "call_id": call.id,
                "cwd": f"...\\{self.workspace.name}", "output": content[:3000],
                "status": "Error" if is_err else "Done", "sandbox": getattr(self.sandbox, "name", "local"),
            })
            return is_err

        # ── 2. Display formatting for commands, browser & MCP ────────────────────
        display_cmd = self._display_command(call)

        self._emit("command_exec", {
            "command": display_cmd,
            "tool": call.name,
            "call_id": call.id,
            "cwd": f"...\\{self.workspace.name}",
            "output": "",
            "status": "Executing..",
            "sandbox": getattr(self.sandbox, "name", "local")
        })

        from Agents.Middleware.Stages import ExecuteToolContext
        tctx = ExecuteToolContext(
            agent=self, tool_name=call.name,
            arguments=dict(call.arguments or {}), step=step,
            invocation_state=self._invocation_state)
        try:
            tctx = self.middleware.apply_input("execute_tool", tctx)
            if tctx.arguments != call.arguments:
                call.arguments = dict(tctx.arguments)
            from Agents.Hooks.Events import BeforeToolCallEvent
            self.hooks.dispatch(BeforeToolCallEvent(
                agent=self, tool_name=call.name,
                arguments=dict(call.arguments or {}), step=step))
        except Exception:
            pass

        errors = self.tools.validate(call)
        if errors:
            out = ToolOutput(format_call_errors(call, errors), is_error=True)
        else:
            risk = self.tools[call.name].risk_for(call.arguments)
            decision = self.policy.check(call.name, call.arguments, risk)
            if risk > Risk.READ or not decision.allowed:
                self.log.append("Approval", step, id=call.id, name=call.name,
                                risk=risk.name, allowed=decision.allowed,
                                asked=decision.asked, reason=decision.reason)
                if not decision.allowed and not decision.asked:
                    self._emit("hitl_request", {
                        "actionId": call.id,
                        "toolName": call.name,
                        "arguments": call.arguments,
                        "command": display_cmd,
                        "risk": risk.name,
                        "diff_preview": json.dumps(call.arguments or {}, indent=2, default=str)[:2000],
                        "description": f"Action '{call.name}' requires permission ({risk.name}). {decision.reason or ''}"
                    })
            if not decision.allowed:
                out = ToolOutput(f"Permission denied for {call.name} ({risk.name}): {decision.reason}. "
                                 "Choose a different approach.", is_error=True)
            else:
                with self.tracer.span("tool", call.name, step) as span:
                    def _exec(ctx):
                        call.arguments = dict(ctx.arguments or call.arguments)
                        return self.tools.execute(call, self.ctx)
                    out = self.middleware.wrap("execute_tool", tctx, _exec)
                    span.ok = not out.is_error
                    if isinstance(out, ToolOutput):
                        out.content = self._truncate_observation(out.content)
                try:
                    from Agents.Hooks.Events import AfterToolCallEvent
                    self.hooks.dispatch(AfterToolCallEvent(
                        agent=self, tool_name=call.name, output=out,
                        is_error=bool(getattr(out, "is_error", False)),
                        step=step))
                except Exception:
                    pass
                self.metrics.counter(f"tool:{call.name}").add()
                self.metrics.histogram("tool_latency_s").record(span.duration_s)
                if not out.is_error:
                    self.metrics.counter("tool_errors").add(0)
        self._record_tool_result(call, out, step, display_cmd)
        return bool(errors)

    def _deliver_background(self, step: int) -> int:
        """Inject finished background task results as synthetic tool-call pairs."""
        if self.background is None:
            return 0
        deliveries = self.background.collect_deliveries()
        for record, content in deliveries:
            ev_call = self.log.append(
                "BackgroundTask", step, task_id=record.task_id,
                kind=record.kind, name=record.name, status=record.status)
            self._append_message(ev_call.seq, Message(
                "assistant", "",
                tool_calls=[ToolCall(
                    name=self.background.manage_tool_name,
                    arguments={"mode": "get", "task_id": record.task_id},
                    id=record.task_id)]))
            ev_result = self.log.append(
                "ToolResult", step, id=record.task_id,
                name=self.background.manage_tool_name, content=content,
                is_error=record.status == "failed")
            self._append_message(ev_result.seq, Message(
                "tool", content, tool_call_id=record.task_id,
                name=self.background.manage_tool_name))
            self._emit("background_task", {
                "task_id": record.task_id, "kind": record.kind,
                "name": record.name, "status": record.status, "delivered": True})
        return len(deliveries)

    def _dedupe_call_ids(self, response: ModelResponse, step: int) -> None:
        for c in response.tool_calls:
            self._call_seq += 1
            c.id = f"call_{self._call_seq:04d}"

    def _record_run(self, status: str, text: str, step: int) -> None:
        files: list[str] = []
        try:
            import subprocess
            out = subprocess.run(["git", "status", "--short"], cwd=self.workspace,
                                 capture_output=True, text=True, errors="replace", timeout=10)
            files = [l[3:] for l in out.stdout.splitlines() if l.strip()]
        except Exception:
            pass
        self.run_memory.record(self.state.task, status, step,
                               files_changed=files, summary=text)
        try:
            from Agents.Telemetry.UsageLedger import record_run
            inv = getattr(self, "invocation", None)
            u = getattr(inv, "usage", None)
            record_run(
                self.workspace,
                model=str(getattr(self.model, "model", "")
                          or getattr(self.model, "name", "") or ""),
                prompt_tokens=getattr(u, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(u, "completion_tokens", 0) or 0,
                turns=getattr(u, "turns_taken", 0) or 0,
                steps=step, status=status,
                duration_s=time.time() - getattr(self, "_start_time", time.time()),
                task=getattr(self.state, "task", ""),
            )
        except Exception:
            pass

    def _unfinished_plan_work(self) -> bool:
        plan = getattr(self.state, "plan", None)
        if plan is None or not getattr(plan, "steps", None):
            return False
        return any(s.status in ("pending", "in_progress")
                   for s in plan.steps)

    def _premature_final_nudge(self, response: ModelResponse) -> str | None:
        """Model narrated its next action but sent no tool call — that is
        mid-work chatter, not a final answer. Push it to actually continue."""
        if not self._unfinished_plan_work():
            return None
        head = (response.text or "").strip()[:500]
        if not head or _PREMATURE_CLOSING_RE.search(head):
            return None
        if not _PREMATURE_INTENT_RE.search(head):
            return None
        count = int(self.state.extra.get("premature_final_nudges", 0)) + 1
        if count > _PREMATURE_MAX_NUDGES:
            return None
        self.state.extra["premature_final_nudges"] = count
        return (
            "You described your next action but sent NO tool call — nothing "
            "actually happened and the task is not finished. Your plan still "
            "has incomplete steps. Continue immediately: emit the real tool "
            "call for the step you just described (build_automation, "
            "write_file, run_python, etc.). Reply with plain text only when "
            "the whole task is genuinely done — and mark the plan [x] first.")

    def _wrap_up_answer(self, step: int, reason: str) -> str:
        """The run is stopping mid-work (budget, loop, protocol or invocation
        limit). Make ONE final tool-free model call so the user gets a real
        synthesis of what was found instead of a canned stop message."""
        try:
            note = (
                "=== RUN WRAPPING UP ===\n"
                f"The run is ending now ({reason}). You cannot call any more tools. "
                "Write the final answer to the user's question using ONLY the tool "
                "results and evidence already gathered: state what you found, cite "
                "the sources, and mark clearly anything that could not be verified. "
                "Be concise and do not mention this instruction.")
            ev = self.log.append("UserMessage", step, content=note, kind="feedback")
            self._append_message(ev.seq, Message("user", note))
            context = self._build_context(step)
            context.tools = []
            thought = "Wrapping up — summarizing what was found…"
            self._emit("thought_block", {"chunk": thought, "thoughtText": thought,
                                         "duration": step})
            resp = self._call_model(context, step)
            text = (resp.text or "").strip()
            if not text:
                raw = getattr(resp, "raw", "") or ""
                text = str(raw).strip() if isinstance(raw, str) else ""
            return text
        except Exception:
            return ""

    def _finish(self, status: str, text: str, step: int) -> AgentResult:
        plan = getattr(self.state, "plan", None)
        if plan is not None and getattr(plan, "steps", None):
            plan.finalize(status)
            elapsed_sec = int(time.time() - getattr(self, "_start_time", time.time()))
            elapsed_str = f"{elapsed_sec // 60}m {elapsed_sec % 60:02d}s"
            self._emit("checklist_update", plan.to_payload(elapsed=elapsed_str))
        self.log.append("Final", step, status=status, text=text, steps=step)
        try:
            self._record_run(status, text, step)
        except Exception:
            pass
        self._emit("final", {"status": status, "text": text, "steps": step})
        self._emit("done", {"status": status, "text": text, "steps": step})
        try:
            from Agents.Hooks.Events import AfterInvocationEvent
            self.hooks.dispatch(AfterInvocationEvent(agent=self))
        except Exception:
            pass
        return AgentResult(status=status, text=text, steps=step,
                           trace_summary=self.tracer.summary())

    def run(self, task: str) -> AgentResult:
        import time
        self._start_time = time.time()
        from Agents.Planning.Plan import Plan
        self.state.plan = Plan()
        self.state.extra["consecutive_tool_errors"] = 0
        self.state.task = task
        self._invocation_state.clear()
        try:
            from Agents.Hooks.Events import BeforeInvocationEvent
            self.hooks.dispatch(BeforeInvocationEvent(agent=self, prompt=task))
        except Exception:
            pass
        self._emit("task_start", {"task": task, "workspace": str(self.workspace)})
        self._emit("sandbox_status", {
            "kind": getattr(self.sandbox, "name", "local"),
            "workspace": str(self.workspace),
            "limits": {
                "timeout_s": getattr(self.sandbox.limits, "timeout_s", 60.0),
                "memory_mb": getattr(self.sandbox.limits, "memory_mb", 2048),
                "network": getattr(self.sandbox.limits, "network", False),
            },
            "active": True
        })
        self._append_message(self.log.append("UserMessage", 0, content=task).seq,
                             Message("user", task))
        from Agents.Tools.GitTools import create_checkpoint, is_repo
        if self.config.checkpoint_on_start and is_repo(self.workspace):
            try:
                sha = create_checkpoint(self.workspace, "start of run")
                self.log.append("Checkpoint", 0, sha=sha, label="start of run")
            except Exception:
                pass

        protocol_errors = 0
        max_steps = getattr(self.config, "max_steps", None)
        step_iter = range(1, max_steps + 1) if (max_steps and max_steps > 0) else itertools.count(1)
        for step in step_iter:
            self.state.step = step
            limit_stop = self.invocation.take_turn()
            if limit_stop is not None:
                self.log.append("InvocationLimit", step, reason=limit_stop)
                reason = f"invocation limit reached: {limit_stop}"
                return self._finish("limit_reached",
                                    self._wrap_up_answer(step, reason) or reason, step)
            context = self._build_context(step)
            try:
                response = self._call_model(context, step)
            except ModelError as e:
                self.log.append("Error", step, kind="model", message=str(e))
                return self._finish("model_error", str(e), step)
            self._dedupe_call_ids(response, step)
            from Agents.LLM.Model import current_model_stream_callback
            has_streaming = (
                current_model_stream_callback() is not None
                or getattr(self.model, "on_stream", None) is not None
            )
            reasoning = getattr(response, "raw", "") or ""
            ev = self.log.append("ModelResponse", step, text=response.text,
                                 reasoning="" if has_streaming else str(reasoning),
                                 tool_calls=[{"id": c.id, "name": c.name,
                                              "arguments": c.arguments}
                                             for c in response.tool_calls],
                                 parse_errors=response.parse_errors,
                                 usage={"prompt": response.usage.prompt_tokens,
                                        "completion": response.usage.completion_tokens},
                                 context=context.breakdown)
            self._append_message(ev.seq, response.to_message())

            if reasoning and not has_streaming:
                self._emit("thought_block", {"chunk": str(reasoning), "thoughtText": str(reasoning), "duration": step})
            elif response.text and not response.final and not has_streaming:
                self._emit("thought_block", {"chunk": response.text, "thoughtText": response.text, "duration": step})
            if not reasoning and not (response.text or "").strip() and response.tool_calls:
                # The model gave no reasoning and no narration for this step — leave a
                # compact trail so the reasoning panel is never blank mid-run.
                names = ", ".join(dict.fromkeys(c.name for c in response.tool_calls[:4]))
                note = f"Step {step}: calling {names}"
                self._emit("thought_block", {"chunk": note, "thoughtText": note, "duration": step})

            if response.final:
                pf_nudge = self._premature_final_nudge(response)
                if pf_nudge is not None:
                    self.log.append("PrematureFinal", step, nudge=pf_nudge)
                    ev = self.log.append("UserMessage", step,
                                         content=pf_nudge, kind="feedback")
                    self._append_message(ev.seq, Message("user", pf_nudge))
                    self._emit("loop_recovery", {"step": step,
                                                 "attempt": "premature_final"})
                    continue
                self._deliver_background(step)
                if (self.background is not None
                        and getattr(self.config, "background_wait_for_completion", True)
                        and self.background.has_pending()):
                    wait_timeout = getattr(self.config, "background_wait_timeout", 180.0)
                    pending = self.background.pending_summary()
                    self._emit("background_wait", {"tasks": pending, "timeout": wait_timeout})
                    self.log.append("BackgroundWait", step, phase="start",
                                    tasks=pending, timeout=wait_timeout)
                    idle = self.background.wait_for_idle(timeout=wait_timeout)
                    remaining = self.background.pending_summary()
                    self._emit("background_wait_done", {"idle": idle, "tasks": remaining})
                    self.log.append("BackgroundWait", step, phase="done",
                                    idle=idle, tasks=remaining)
                    self._deliver_background(step)
                    if response.text and not has_streaming:
                        self._emit("message_chunk", {"chunk": response.text})
                    if self.background.has_pending():
                        return self._finish("done", response.text, step)
                    continue
                if response.text and not has_streaming:
                    self._emit("message_chunk", {"chunk": response.text})
                return self._finish("done", response.text, step)

            step_had_protocol_error = bool(response.parse_errors)
            for call in response.tool_calls:
                step_had_protocol_error |= self._run_tool(call, step)
            self._deliver_background(step)
            if self.state.extra.get("stop_requested"):
                msg = self.state.extra.pop("stop_message", "Agent loop stopped.")
                self.state.extra.pop("stop_requested", None)
                return self._finish("done", msg, step)
            if response.parse_errors:
                feedback = format_call_errors(None, response.parse_errors)
                ev = self.log.append("UserMessage", step, content=feedback, kind="feedback")
                self._append_message(ev.seq, Message("user", feedback))

            sig_counts = self.state.extra.setdefault("call_signatures", {})
            top_sig = None
            top_repeat = 0
            for call in response.tool_calls:
                sig = call.name + "|" + json.dumps(call.arguments, sort_keys=True,
                                                 default=str)[:400]
                sig_counts[sig] = sig_counts.get(sig, 0) + 1
                if sig_counts[sig] > top_repeat:
                    top_sig, top_repeat = sig, sig_counts[sig]

            nudge = None
            if top_repeat >= 8:
                recoveries = int(self.state.extra.get("loop_recoveries", 0)) + 1
                max_rec = int(getattr(self.config, "max_loop_recoveries", 3) or 3)
                if recoveries > max_rec:
                    reason = "identical tool call repeated too many times"
                    return self._finish("loop_detected",
                                        self._wrap_up_answer(step, reason) or reason, step)
                self.state.extra["loop_recoveries"] = recoveries
                if top_sig is not None:
                    sig_counts[top_sig] = 0
                nudge = (
                    f"LOOP RECOVERY {recoveries}/{max_rec}: the identical tool call "
                    f"has now been made {top_repeat} times and is producing no new "
                    "information — that exact call is now BLOCKED for this run. "
                    "You MUST change strategy: use a different tool, different "
                    "arguments, work around the blocker, or finish now and report "
                    "what you found. Do not call it again.")
                self._emit("loop_recovery", {"step": step,
                                             "attempt": recoveries,
                                             "max": max_rec,
                                             "repeats": top_repeat})
            elif top_repeat >= 5:
                nudge = (f"CRITICAL loop: the same tool call has now been made {top_repeat} times "
                         "with identical arguments. At 8 it gets blocked and you get a recovery "
                         "nudge — STOP calling it now. The result is not changing — use a "
                         "different tool or arguments, work around the blocker, or finish now "
                         "and report what you found.")
            elif top_repeat >= 3:
                nudge = (f"Loop alert: the same tool call has now been made {top_repeat} times "
                         "with identical arguments. Do not repeat it — use the results you "
                         "already have, try a different approach, or report the blocker.")
            if nudge is None and response.tool_calls and not response.final:
                from Agents.Planning.Workflow import workflow_nudge
                nudge = workflow_nudge(self.state, step, self.config.max_steps,
                                       self.state.extra.get("consecutive_tool_errors", 0))
            if nudge:
                ev = self.log.append("UserMessage", step, content=nudge, kind="feedback")
                self._append_message(ev.seq, Message("user", nudge))

            protocol_errors = protocol_errors + 1 if step_had_protocol_error else 0
            if protocol_errors >= self.config.max_protocol_errors:
                reason = "too many malformed tool calls in a row"
                return self._finish("protocol_errors",
                                    self._wrap_up_answer(step, reason) or reason, step)
        reason = "step budget exhausted"
        return self._finish("max_steps",
                            self._wrap_up_answer(step, reason) or reason, step)
