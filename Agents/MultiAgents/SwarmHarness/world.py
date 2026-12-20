"""The swarm's environment: one MCP server for the whole run.

Agents reach it through their relay (envlink.py); requests are tagged with
the caller's folder, never what it claims to be. It may also `swarm/send`.
"""
import asyncio
import json
import subprocess
import time

from .store import log


class World:
    """The swarm's environment: one MCP server over stdio for the whole run, started by the
    harness outside every sandbox, so its state is out of the agents' reach.

    Agents reach it through their relay (envlink.py): a request lands in the agent's folder, we
    pass it on with `_meta["swarm/caller"]` set to that agent - the folder it came from, never
    what it says - and write the answer back. Plain MCP, plus two extras:
      - it may send `swarm/send {to, text}`: a message to an agent, from the world (it wakes them)
      - we send it `swarm/stopped {agent}` when an agent stops for good, so it doesn't wait on it
    It is started with `--dir <run>/environment` (its own folder) and `--agents a,b,c`."""

    def __init__(self, spec, run, db, on_message):
        self.name, self.command, self.run, self.db = spec["name"], spec["command"], run, db
        self.folder, self.on_message = run / "environment", on_message
        self.pending, self.counter, self.proc, self.calls = {}, 0, None, set()
        self.last = time.time()  # when it last said or heard anything

    async def open(self, agents, everyone):
        """everyone: a function giving the agents now in the run (spawned ones too), for the relay loop."""
        self.folder.mkdir(exist_ok=True)
        with open(self.run / "logs" / f"{self.name}.stderr", "ab") as errors:
            self.proc = await asyncio.create_subprocess_exec(
                *self.command, "--dir", str(self.folder), "--agents", ",".join(agents), cwd=self.folder,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, limit=16 * 1024 * 1024)
        self.reader = asyncio.create_task(self.read())
        result, error = await self.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "agentverse-swarms", "version": "0.1"}})
        if error:
            raise RuntimeError(f"the environment didn't start: {error}")
        self.notify("notifications/initialized", {})
        log(self.db, self.name, "environment_start", command=self.command, server=result.get("serverInfo"))
        self.pump = asyncio.create_task(self.relay_all(everyone))

    async def relay_all(self, everyone):
        """Its own loop, not the PostOffice's: agents list its tools while they are still starting."""
        while self.proc.returncode is None:
            for agent in everyone():
                self.relay(agent)
            await asyncio.sleep(0.05)

    def notify(self, method, params):
        if self.proc and self.proc.returncode is None:
            self.last = time.time()
            self.proc.stdin.write((json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n").encode())

    async def request(self, method, params):
        self.counter += 1
        answer = asyncio.get_running_loop().create_future()
        self.pending[self.counter] = answer
        self.last = time.time()
        self.proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": self.counter, "method": method,
                                           "params": params}) + "\n").encode())
        await self.proc.stdin.drain()
        return await answer

    async def read(self):
        try:
            async for raw in self.proc.stdout:
                self.last = time.time()
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if message.get("id") in self.pending:
                    self.pending.pop(message["id"]).set_result((message.get("result"), message.get("error")))
                elif message.get("method") == "swarm/send":
                    params = message.get("params") or {}
                    self.on_message(params.get("to"), str(params.get("text") or ""))
        finally:  # it stopped: nobody waits forever
            for answer in self.pending.values():
                if not answer.done():
                    answer.set_result((None, {"code": -32000, "message": "the environment stopped"}))
            self.pending.clear()
            log(self.db, self.name, "environment_stopped", code=self.proc.returncode)

    def relay(self, agent):
        """Pass on what the agent's relay left in its folder."""
        for path in sorted((agent.relay / "out").glob("*.json")):
            taken = path.with_suffix(".taken")
            try:
                path.rename(taken)  # once only
            except OSError:
                continue
            task = asyncio.create_task(self.call(agent, taken))
            self.calls.add(task)
            task.add_done_callback(self.calls.discard)

    async def call(self, agent, path):
        try:
            asked = json.loads(path.read_text())
            params = dict(asked.get("params") or {})
            params["_meta"] = {**(params.get("_meta") or {}), "swarm/caller": agent.id}
            result, error = await self.request(str(asked.get("method")), params)
        except (OSError, ValueError, TypeError) as failure:
            result, error = None, {"code": -32602, "message": f"unreadable request: {failure}"}
        path.unlink(missing_ok=True)
        answer = agent.relay / "in" / path.with_suffix(".json").name
        answer.parent.mkdir(parents=True, exist_ok=True)
        temp = answer.with_suffix(".tmp")
        temp.write_text(json.dumps({"error": error} if error else {"result": result}))
        temp.rename(answer)  # the relay sees all of it or nothing

    async def close(self):
        if getattr(self, "pump", None):
            self.pump.cancel()
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except TimeoutError:
                self.proc.kill()
