"""PostOffice — the only thing that decides who runs next.

Delivers messages (mailbox.py outbox files), wakes idle agents, enforces
policies/budgets, settles expect_reply requests, and spawns agents.
"""
import asyncio
import json
import re
import time
import uuid

from .agents import agent_for
from .config import PROJECT
from .launch import in_the_world, setup, where_things_are
from .sandbox import adapter as adapter_of
from .store import log
from .world import World


MAX_TURNS = 20  # turns per agent: the first one, then every wake-up
TURN_TIMEOUT = 15 * 60  # seconds
MAX_SENDS = 10  # messages per turn
STARTUP_TIMEOUT = 120  # seconds to start a process and open its session
GRACE = 10  # seconds an agent over budget gets to stop before it is killed


class PostOffice:
    """Delivers messages and wakes agents. The only thing that decides who runs next.

    An agent sends by writing a file into its own outbox (mailbox.py). We pick
    it up, record it, and put it in the recipient's inbox. An idle agent with
    mail gets one prompt holding all of it. A busy one gets it when its turn
    ends. When nobody is busy and no mail is left, the swarm is done.

    A message sent with expect_reply is a request: the sender is owed exactly
    one answer - the reply, a receipt ("ended its turn without replying"),
    or a failure. Those answers never ask for anything back, so they can't loop.

    Who may message whom comes from the swarm's policies (expanded at launch
    into swarm.json "grants"). On top of that, every message shown to an agent
    may be answered once - like a stateful firewall letting the reply back in.
    A note, in the turn it's read; a request, until it's answered. An agent that
    ends its turn without answering is reported to the asker (a receipt) - unless
    it is waiting on someone itself, so A asks B, B asks C, C answers, B answers A. Agents not in swarm.start stay dormant: no process, no
    session, until their first message.
    """

    def __init__(self, run, swarm, db, price_list=None):
        self.db, self.folder, self.price_list = db, run, price_list or {}
        self.policies = swarm.get("policies") or {}
        self.templates = {t["id"]: t for t in swarm.get("templates") or []}
        self.shared = (swarm.get("swarm") or {}).get("shared") or []
        self.private = bool((swarm.get("swarm") or {}).get("private"))
        self.project = swarm.get("project")
        self.max_agents = swarm.get("max_agents") or 8
        world = swarm.get("environment")
        self.env_name = world["name"] if world else None
        self.world = World(world, run, db, self.from_world) if world else None
        team = [spec["id"] for spec in swarm["agents"]]
        self.agents = {spec["id"]: agent_for(spec)(spec, run, db, team) for spec in swarm["agents"]}
        everyone = {i: {"send": [t for t in team if t != i], "write": []} for i in team}
        self.grants = swarm["grants"] if "grants" in swarm else everyone  # runs from before policies: everyone
        self.start = swarm.get("start") or team
        for agent in list(self.agents.values()):
            self.enrol(agent)
            if agent.id not in self.start:
                agent.state = "dormant"
        self.requests = {}  # message id -> (from, to): answers still owed
        self.budget = swarm.get("budget_tokens") or sum(a.budget for a in self.agents.values())
        self.warned = self.halted = False  # the whole swarm: 80% used / out of budget
        self.changed = asyncio.Event()
        self.turns = set()  # running turn tasks

    def enrol(self, agent):
        agent.price = self.price_list.get(agent.spec["model"])
        agent.world = self.env_name
        agent.grants = self.grants[agent.id]
        agent.on_tokens = lambda: self.check_budget(agent)
        spawn = self.grants[agent.id].get("spawn")
        agent.templates = spawn["templates"] if spawn else []
        agent.depth = spawn["depth"] if spawn and not agent.parent else agent.depth

    def raw(self, policy_names):
        """config.rights() on the frozen policies: send rules (ids or "*"), write, spawn, network, read."""
        send, write, read, spawn, network = set(), set(), set(), None, True
        for name in policy_names or []:
            policy = self.policies.get(name) or {}
            send |= set(policy.get("send") or [])
            write |= set(policy.get("write") or [])
            read |= set(policy.get("read") or []) | set(policy.get("write") or [])
            network = network and policy.get("network") is not False
            if policy.get("spawn"):
                s = policy["spawn"]
                spawn = spawn or {"templates": set(), "max": 0, "depth": 0}
                spawn["templates"] |= set(s["templates"])
                spawn["max"], spawn["depth"] = max(spawn["max"], s["max"]), max(spawn["depth"], s["depth"])
        return send, write, spawn, network, read

    # ---- spawning

    def spawn(self, parent, envelope):
        """spawn_agent: create an agent from a template. It never gets more than its creator:
        rights, generations below it, and budget (taken out of the creator's)."""
        template = self.templates.get(envelope.get("spawn"))
        name, task = envelope.get("name") or "", str(envelope.get("task") or "").strip()
        grant = self.grants[parent.id].get("spawn")
        cost = template["budget_tokens"] if template else 0
        left = parent.budget - parent.tokens
        why = (
            "the swarm is out of budget" if self.halted else
            f"{parent.id} was stopped" if parent.exhausted or parent.state == "failed" else
            f"{parent.id} may not create agents" if not grant else
            f"{parent.id} may not use a template called {envelope.get('spawn')!r}"
            if not template or template["id"] not in grant["templates"] else
            f"{parent.id} has already created {grant['max']}, its limit" if parent.spawned >= grant["max"] else
            "agents it was created with can't create more (depth limit)" if parent.depth < 1 else
            "a name is lowercase letters, digits and dashes" if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) else
            f"there is already an agent called {name}" if name in self.agents else
            f"the run already has {self.max_agents} agents, its limit" if len(self.agents) >= self.max_agents else
            "no task given" if not task else
            f"its budget ({cost:,} tokens) is more than {parent.id} has left ({left:,})" if cost >= left else None)
        if why:
            log(self.db, parent.id, "spawn_refused", name=name, template=envelope.get("spawn"), reason=why)
            parent.inbox.append({"id": None, "from": name or "?", "to": parent.id, "kind": "refused", "request": None,
                                 "text": f"spawn_agent({envelope.get('spawn')}, {name}) was refused: {why}", "wake": True})
            return
        # Its rights: what its template's policies say, cut down to what its creator has.
        send, write, sub, network, read = self.raw(template.get("policies"))
        mine = self.grants[parent.id]
        can = {"send": [i for i in self.agents if ("*" in send or i in send) and (i in mine["send"] or i == parent.id)],
               "write": [f for f in [*self.shared, PROJECT] if f in write and f in mine["write"]], "spawn": None,
               "network": network and mine.get("network", True),
               "read": [f for f in self.shared if f in mine.get("read", self.shared) and (f in read or not self.private)]}
        if parent.id not in can["send"]:
            can["send"].append(parent.id)  # it can always talk to whoever created it
        depth = min(sub["depth"], parent.depth - 1) if sub else 0
        if sub and depth >= 1:
            can["spawn"] = {"templates": sorted(sub["templates"] & set(grant["templates"])),
                            "max": min(sub["max"], grant["max"]), "depth": depth}
        team = [*self.agents, name]
        spec = {**template, "id": name, "parent": parent.id, "template": template["id"],
                "adapter": adapter_of(template["command"]),
                "command": setup(self.folder, name, template["command"], can, self.private,
                                 project=self.project),
                "prompt": template["prompt"].rstrip() + "\n\n" + where_things_are(
                    self.folder, name, team, self.shared, can, self.start, self.templates, parent=parent.id,
                    project=self.project, private=self.private) + in_the_world(self.env_name),
                "cwd": self.project if PROJECT in can["write"] else None}
        parent.budget -= cost  # its budget comes out of its creator's
        parent.spawned += 1
        parent.children.append(name)
        self.grants[name] = can
        self.grants[parent.id]["send"].append(name)
        for other in list(self.agents.values()):  # "*" means everyone - including agents created later
            if other.id != parent.id and "*" in self.raw(other.spec.get("policies"))[0]:
                self.grants[other.id]["send"].append(name)
        child = agent_for(spec)(spec, self.folder, self.db, team)
        child.depth, child.state = depth, "dormant"
        self.agents[name] = child
        self.enrol(child)
        log(self.db, parent.id, "agent_spawned", child=name, template=template["id"], model=template["model"],
            budget=cost, parent_budget=parent.budget, task=task)
        self.publish()
        # The task is an ordinary request from the creator: it starts the child, and the
        # creator is guaranteed an answer (a reply, a receipt, or a failure).
        self.accept(parent, {"id": f"{envelope.get('id')}-task", "to": name, "text": task, "expect_reply": True})

    # ---- mail in

    def collect(self, agent):
        """Read everything in one agent's outbox, oldest first."""
        for path in sorted(agent.outbox.glob("*.json"), key=lambda p: p.stat().st_mtime):
            try:
                envelope = json.loads(path.read_text())
            except (OSError, ValueError):
                log(self.db, agent.id, "message_rejected", reason="unreadable", file=path.name)
            else:
                if "spawn" in envelope:
                    self.spawn(agent, envelope)
                else:
                    self.accept(agent, envelope)
            path.unlink(missing_ok=True)  # recorded first, then removed

    def accept(self, sender, envelope):
        to = envelope.get("to")
        reason = (
            "sent after it was stopped" if sender.state == "failed" else
            "sent after the budget ran out" if sender.exhausted else
            "no such teammate" if to not in self.agents else
            "can't message yourself" if to == sender.id else
            "empty" if not str(envelope.get("text") or "").strip() else
            f"more than {MAX_SENDS} messages in one turn" if sender.sends >= MAX_SENDS else None)
        if not reason and self.db.execute("select 1 from messages where sender = ? and client_id = ?",
                                          (sender.id, envelope.get("id"))).fetchone():
            return  # seen it already
        may_start = not reason and to in self.grants[sender.id]["send"]
        answering = None
        if not reason:
            answering, reason = self.reply_to(sender, to, envelope.get("in_reply_to"), may_start)
        if not reason and answering is None and not may_start:
            reason = f"{sender.id}'s policies don't let it start a conversation with {to}"
        if reason:
            log(self.db, sender.id, "message_rejected", to=to, reason=reason)
            return
        if answering is not None:
            del sender.may_reply[answering]  # one reply per message
        # A reply-only agent can answer, but not ask back: that would be starting a conversation.
        ask = bool(envelope.get("expect_reply")) and (may_start or answering is None)
        cur = self.db.execute(
            "insert into messages (ts, sender, recipient, client_id, text, expect_reply, in_reply_to)"
            " values (?, ?, ?, ?, ?, ?, ?)",
            (time.time(), sender.id, to, envelope.get("id"), envelope["text"], ask, answering))
        sender.sends += 1
        message = {"id": cur.lastrowid, "from": sender.id, "to": to, "text": envelope["text"],
                   "expect_reply": ask, "kind": "message", "in_reply_to": answering}
        # Don't wake them: only for a note nobody has to act on. A request, or a
        # reply, always wakes.
        message["wake"] = envelope.get("wake", True) is not False or ask or answering is not None
        log(self.db, sender.id, "message", msg=message["id"], to=to, text=message["text"],
            expect_reply=ask, in_reply_to=answering, wake=message["wake"])
        settles = [answering] if answering is not None else []
        if answering is not None and envelope.get("in_reply_to") is None:
            settles += [r for r in sender.handling if r != answering and self.requests.get(r) == (to, sender.id)]
        for request in settles:
            if self.requests.get(request) == (to, sender.id):
                self.requests.pop(request)
                sender.may_reply.pop(request, None)
                log(self.db, to, "completion", request=request, by=sender.id, how="reply", message=message["id"])
        if ask:
            self.requests[message["id"]] = (sender.id, to)
        self.deliver(message)
        if ask or settles:
            self.publish()  # who is waiting on whom changed

    def reply_to(self, sender, to, said, may_start):
        """Which message this one answers: one shown to `sender` this turn, or a request it still owes.

        Returns (message id or None, reason to refuse or None). The same answer
        decides both whether a reply-only agent may send it and which request it
        settles. Without in_reply_to, it is inferred only when there's no doubt."""
        rights = sender.may_reply  # message id -> who sent it
        if said is not None:
            if rights.get(said) == to:
                return said, None
            if may_start:
                return None, None  # an old or wrong number: still a message, just not a reply
            return None, f"[{said}] isn't a message from {to} that {sender.id} can still answer"
        mine = [m for m, frm in rights.items() if frm == to]
        asked = [m for m in mine if self.requests.get(m) == (to, sender.id)]
        if len(mine) == 1:
            return mine[0], None
        if asked:
            return min(asked), None  # several requests from them: a reply with no number answers them all
        if mine and not may_start:
            return None, f"several messages from {to} this turn: say which one with in_reply_to"
        return None, None

    def from_world(self, to, text):
        """A message from the environment: like a teammate's, but nobody can answer it with send_message."""
        if to not in self.agents or not text.strip():
            log(self.db, self.env_name, "message_rejected", to=to, reason="no such agent" if to not in self.agents else "empty")
            return
        cur = self.db.execute(
            "insert into messages (ts, sender, recipient, client_id, text, expect_reply, in_reply_to)"
            " values (?, ?, ?, ?, ?, ?, ?)", (time.time(), self.env_name, to, uuid.uuid4().hex, text, False, None))
        message = {"id": cur.lastrowid, "from": self.env_name, "to": to, "text": text, "expect_reply": False,
                   "kind": "message", "in_reply_to": None, "wake": True}
        log(self.db, self.env_name, "message", msg=message["id"], to=to, text=text, expect_reply=False,
            in_reply_to=None, wake=True)
        self.deliver(message)

    def deliver(self, message):
        recipient = self.agents[message["to"]]
        if recipient.state in ("done", "failed"):
            log(self.db, message["from"], "undeliverable", message=message["id"], to=recipient.id,
                reason=recipient.state)
            if message["kind"] == "message" and message["expect_reply"]:
                self.complete(message["id"], "failure", f"{recipient.id} has {recipient.state}")
            return
        recipient.inbox.append(message)
        self.changed.set()

    def complete(self, request, how, why):
        """Settle a request that won't get a reply: tell whoever asked."""
        asker, asked = self.requests.pop(request)
        log(self.db, asker, "completion", request=request, by=asked, how=how, why=why)
        notice = {"id": None, "from": asked, "to": asker, "kind": how, "request": request, "text": why, "wake": True}
        self.publish()
        if self.agents[asker].state not in ("done", "failed"):
            self.agents[asker].inbox.append(notice)
            self.changed.set()

    def publish(self):
        """Write who is busy, for mailbox.py to tell senders. Renamed into place: never half-written."""
        status = {a.id: {"state": a.state, "queued": len(a.inbox), "may_send": self.grants[a.id]["send"],
                         "may_reply": sorted(set(a.may_reply.values())),
                         "waiting_on": sorted({to for asker, to in self.requests.values() if asker == a.id}),
                         "spawn": a.templates and {"templates": a.templates, "depth": a.depth,
                                                   "left": self.grants[a.id]["spawn"]["max"] - a.spawned}}
                  for a in self.agents.values()}
        path = next(iter(self.agents.values())).status
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(status))
        temp.replace(path)

    # ---- budgets

    def spent(self):
        return sum(a.tokens for a in self.agents.values())

    def check_budget(self, agent):
        """Called on every usage update. At 80%: a warning in the next prompt. At 100%: stop.

        Two limits: the agent's own, and the whole swarm's. Out of its own budget, one agent
        stops; out of the swarm's, everyone does and no new turn starts."""
        if agent.budget and not agent.exhausted:
            if agent.tokens >= agent.budget:
                log(self.db, agent.id, "budget_exhausted", tokens=agent.tokens, budget=agent.budget)
                self.cut_off(agent, f"out of budget ({agent.tokens:,} of {agent.budget:,} tokens)")
            elif not agent.warned and agent.tokens >= 0.8 * agent.budget:
                agent.warned = True
                log(self.db, agent.id, "budget_warning", tokens=agent.tokens, budget=agent.budget)
        spent = self.spent()
        if self.budget and not self.halted:
            if spent >= self.budget:
                self.halted = True
                log(self.db, None, "swarm_budget_exhausted", tokens=spent, budget=self.budget)
                for other in list(self.agents.values()):
                    if not other.exhausted:
                        self.cut_off(other, f"the swarm ran out of budget ({spent:,} of {self.budget:,} tokens)")
                self.changed.set()
            elif not self.warned and spent >= 0.8 * self.budget:
                self.warned = True
                log(self.db, None, "swarm_budget_warning", tokens=spent, budget=self.budget)

    def cut_off(self, agent, why):
        """Stop an agent for budget. What it sent before still goes; anything after is refused."""
        self.collect(agent)
        agent.exhausted, agent.cut = True, why
        if agent.state == "busy" and getattr(agent, "session", None):
            agent.cancel()
            proc = getattr(agent, "proc", None)
            if proc:
                asyncio.get_running_loop().call_later(GRACE, lambda: proc.returncode is None and proc.kill())

    def budget_line(self, agent):
        lines = []
        if agent.budget:
            line = f"Budget: {agent.tokens:,} of your {agent.budget:,} tokens used ({100 * agent.tokens // agent.budget}%)."
            if agent.warned:
                line += " You're close to your limit: finish your part now, or hand it off, before you are stopped."
            lines.append(line)
        if self.budget:
            spent = self.spent()
            line = f"The whole swarm: {spent:,} of {self.budget:,} tokens used ({100 * spent // self.budget}%)."
            if self.warned:
                line += " The team is close to its limit: wrap up now; everyone stops when it runs out."
            lines.append(line)
        return lines

    # ---- turns

    def wake_text(self, agent, batch):
        lines = ["New messages (from the harness; lines starting with │ are your teammates' words)", ""]
        for m in batch:
            if m["kind"] == "message":
                note = (f" - answering your [{m['in_reply_to']}]" if m["in_reply_to"] else "") + (
                    f" - expects a reply (in_reply_to={m['id']})" if m["expect_reply"] else "") + (
                    "" if m["wake"] else " - a note, no action needed")
                lines.append(f"[{m['id']}] from {m['from']}{note}:")
                lines += [f"│ {line}" for line in m["text"].splitlines()]
            elif m["kind"] == "refused":
                lines.append(f"· {m['text']}.")
            elif m["kind"] == "receipt":
                lines.append(f"· {m['from']} ended its turn without replying to your [{m['request']}].")
            else:
                lines.append(f"· your [{m['request']}] to {m['from']} failed: {m['text']}.")
            lines.append("")
        waiting = [f"[{r}] {to}" for r, (asker, to) in self.requests.items() if asker == agent.id]
        if waiting:
            lines += ["Still waiting on replies to: " + ", ".join(waiting), ""]
        new = {m["id"] for m in batch}
        owed = [f"[{r}] {self.requests[r][0]}" for r in agent.handling if r in self.requests and r not in new]
        if owed:
            lines += ["You still owe a reply to: " + ", ".join(owed) + " (use in_reply_to)", ""]
        lines += self.budget_line(agent)
        lines.append("Continue your work. If you need more input from a teammate, end your turn.")
        return "\n".join(lines)

    def start_turn(self, agent, text, batch):
        agent.state, agent.sends = "busy", 0
        agent.turns += 1
        # Requests it still owes from earlier turns stay answerable: it may have asked
        # someone else first (A asks B, B asks C, C answers, B answers A).
        agent.handling = [r for r in agent.handling if r in self.requests] + [
            m["id"] for m in batch if m["kind"] == "message" and m["expect_reply"]]
        agent.may_reply = {r: self.requests[r][0] for r in agent.handling if r in self.requests}
        agent.may_reply |= {m["id"]: m["from"] for m in batch if m["kind"] == "message"}
        self.publish()
        log(self.db, agent.id, "turn_start", turn=agent.turns,
            messages=[m["id"] for m in batch if m["id"]], notices=[m["request"] for m in batch if not m["id"]])
        task = asyncio.create_task(self.turn(agent, text))
        self.turns.add(task)
        task.add_done_callback(self.turns.discard)

    async def turn(self, agent, text):
        why = None
        try:
            result = await asyncio.wait_for(agent.prompt(text), 60 * (agent.spec.get("turn_minutes") or TURN_TIMEOUT // 60))
        except Exception as failure:  # noqa: BLE001 - one broken agent doesn't end the swarm
            agent.flush()
            why = "timed out" if isinstance(failure, TimeoutError) else f"{type(failure).__name__}: {failure}"
        self.collect(agent)  # what it sent before the turn ended counts - before anything else
        if agent.exhausted:
            why = agent.cut
        if agent.state == "failed":
            why = why or "stopped"  # stopped from outside while it worked; fail() won't log it twice
        if why:
            self.fail(agent, why)  # fails every request still owed by it
        else:
            log(self.db, agent.id, "turn_end", turn=agent.turns, stop=result.get("stopReason"), tokens=agent.tokens,
                cost=round(agent.cost, 6))
            # A request it hasn't answered: if it is waiting on someone itself, it's
            # probably finding out - the request stays open. If not, the asker is told.
            # Unread mail counts too: an answer may have come in during this turn.
            waiting = bool(agent.inbox) or any(asker == agent.id for asker, _ in self.requests.values())
            for request in agent.handling:
                if request in self.requests and not waiting:
                    self.complete(request, "receipt", f"{agent.id} ended its turn without replying")
            agent.handling = [r for r in agent.handling if r in self.requests]
            agent.state = "idle"
        agent.may_reply = {}  # notes are answerable in the turn they're seen; owed requests carry over
        if agent.state == "failed":
            agent.handling = []
        self.changed.set()

    def fail(self, agent, why):
        if agent.state == "failed":
            return
        busy = agent.state == "busy"
        agent.state = "failed"
        if busy and getattr(agent, "session", None):
            agent.cancel()
        if getattr(agent, "proc", None) and agent.proc.returncode is None:
            asyncio.get_running_loop().call_later(GRACE, lambda p=agent.proc: p.returncode is None and p.kill())
        log(self.db, agent.id, "agent_error", error=why)
        if self.world:
            self.world.notify("swarm/stopped", {"agent": agent.id})
        for request, (_, asked) in list(self.requests.items()):
            if asked == agent.id:
                self.complete(request, "failure", f"{agent.id} failed ({why})")
        agent.inbox.clear()
        for name in agent.children:  # what it created goes with it
            self.fail(self.agents[name], f"{agent.id}, which created it, stopped")

    # ---- the whole run

    async def run(self):
        async def open_one(agent):
            log(self.db, agent.id, "agent_start", model=agent.spec["model"], command=agent.spec["command"])
            try:
                await asyncio.wait_for(agent.open(), STARTUP_TIMEOUT)
            except Exception as failure:  # noqa: BLE001
                self.fail(agent, f"didn't start: {type(failure).__name__}: {failure}")
            else:
                self.start_turn(agent, agent.spec["prompt"] + "\n\n" + "\n".join(self.budget_line(agent)), [])

        if self.world:
            try:
                await asyncio.wait_for(self.world.open(list(self.agents), lambda: list(self.agents.values())),
                                       STARTUP_TIMEOUT)
            except Exception as failure:  # noqa: BLE001 - no world, nothing to do
                log(self.db, self.env_name, "environment_error", error=f"{type(failure).__name__}: {failure}")
                errors = self.folder / "logs" / f"{self.env_name}.stderr"
                said = errors.read_text(errors="replace").strip().splitlines() if errors.exists() else []
                why = f"the `{self.env_name}` environment didn't start: {said[-1] if said else failure}"
                for agent in list(self.agents.values()):
                    if agent.state != "failed":
                        self.fail(agent, why)
                return
        await asyncio.gather(*(open_one(a) for a in self.agents.values() if a.id in self.start))
        while True:
            for agent in list(self.agents.values()):
                self.collect(agent)
            for agent in list(self.agents.values()):
                if self.halted:
                    break  # out of budget: no new turns, only waiting for the running ones to stop
                if agent.state == "dormant" and any(m["wake"] for m in agent.inbox):
                    batch, agent.inbox = agent.inbox, []
                    agent.state = "starting"
                    task = asyncio.create_task(self.first_wake(agent, batch))
                    self.turns.add(task)
                    task.add_done_callback(self.turns.discard)
                if agent.state == "idle" and any(m["wake"] for m in agent.inbox):
                    limit = agent.spec.get("max_turns") or MAX_TURNS
                    if agent.turns >= limit:
                        self.fail(agent, f"reached {limit} turns")
                        continue
                    batch, agent.inbox = agent.inbox, []
                    self.start_turn(agent, self.wake_text(agent, batch), batch)
            busy = any(a.state in ("starting", "busy") for a in self.agents.values())
            mail = any(m["wake"] for a in self.agents.values() if a.state in ("idle", "dormant") for m in a.inbox)
            if self.halted and not busy:
                return  # out of budget, and everyone has stopped
            world_busy = self.world and (self.world.calls or time.time() - self.world.last < 2)
            if not busy and not mail and not world_busy and not any(
                    any(a.outbox.glob("*.json")) for a in self.agents.values()):
                return  # quiescent: nobody working, nothing to deliver, the world has gone quiet
            self.publish()
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), 0.5)  # a turn ended, or check outboxes again
            except TimeoutError:
                pass

    async def first_wake(self, agent, batch):
        """A dormant agent's first mail: start it, and give it its role and the mail together."""
        log(self.db, agent.id, "agent_start", model=agent.spec["model"], command=agent.spec["command"])
        try:
            await asyncio.wait_for(agent.open(), STARTUP_TIMEOUT)
            self.start_turn(agent, agent.spec["prompt"] + "\n\n" + self.wake_text(agent, batch), batch)
        except Exception as failure:  # noqa: BLE001 - whatever breaks, it must not stay "starting"
            agent.inbox = batch + agent.inbox
            self.fail(agent, f"didn't start: {type(failure).__name__}: {failure}")
            self.changed.set()

    async def close(self):
        for agent in list(self.agents.values()):
            if agent.inbox:
                log(self.db, agent.id, "unread", messages=[m["id"] for m in agent.inbox if m["id"]])
        for task in self.turns:
            task.cancel()
        for agent in list(self.agents.values()):
            if agent.state == "dormant":
                log(self.db, agent.id, "agent_done", stop="never started", turns=0, tokens=0)
                agent.state = "done"
            elif agent.state != "failed":
                agent.state = "done"
                log(self.db, agent.id, "agent_done", stop="out of budget" if agent.exhausted else "quiescent",
                    turns=agent.turns, tokens=agent.tokens, cost=round(agent.cost, 6))
            await agent.close()
        if self.world:
            await self.world.close()
        self.publish()
