"""Minimal stdio client for the installed Codex app server. No API keys or model fallback."""

import asyncio
import json
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

MODEL = "gpt-6.3-astra"
EFFORT = "ultra"
UNAVAILABLE = (
    "GPT-6.3 Astra with Ultra reasoning is unavailable. Check your Codex version and ChatGPT plan."
)
MISSING = "Install or update Codex and sign in with ChatGPT to use GPT-6.3 Astra · Ultra."
SIGN_IN = "Sign in to Codex with ChatGPT, then retry the connection."
INVALID = "Codex returned an incompatible response. Update Codex and try again."


class ReviewError(Exception):
    """Messages are safe to show. Never return raw protocol or subprocess logs."""


def executable():
    # Finder's PATH normally excludes both Homebrew and the ChatGPT application.
    path = shutil.which("codex")
    if path:
        return path
    for folder in (
        Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS"),
        Path("/Applications/Codex.app/Contents/Resources"),
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path.home() / ".local/bin",
    ):
        candidate = folder / "codex"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise ReviewError(MISSING)


def failure(error):
    hint = str(error).lower()
    if any(
        v in hint for v in ("rate limit", "ratelimit", "usage limit", "usage_limit", "quota", "429")
    ):
        return ReviewError("Codex usage limit reached. Check your allowance and try again later.")
    if any(v in hint for v in ("unauthorized", "authentication", "login", "sign in", "401")):
        return ReviewError(SIGN_IN)
    if any(
        v in hint
        for v in ("unsupported", "not supported", "reasoning effort", "model_not_found", "403")
    ):
        return ReviewError(UNAVAILABLE)
    return ReviewError("The Codex review could not finish. Check the connection and try again.")


class Codex:
    def __init__(self, process):
        self.process = process
        self.counter = 0
        self.pending = []

    async def write(self, request):
        self.process.stdin.write(json.dumps(request).encode() + b"\n")
        await self.process.stdin.drain()

    async def read(self):
        line = await self.process.stdout.readline()
        if not line:
            raise ReviewError("Codex stopped unexpectedly. Update Codex or check your sign-in.")
        msg = json.loads(line)
        if "method" in msg and "id" in msg:
            # No interactive approvals, external actions, or tool results.
            await self.write(
                {"id": msg["id"], "error": {"code": -32601, "message": "Unavailable in Scora"}}
            )
        return msg

    async def rpc(self, method, params):
        self.counter += 1
        await self.write({"method": method, "params": params, "id": self.counter})
        while True:
            msg = await self.read()
            if "method" in msg:
                if msg["method"] in (
                    "item/completed",
                    "turn/completed",
                    "model/rerouted",
                    "error",
                    "thread/tokenUsage/updated",
                ):
                    self.pending.append(msg)
                continue
            if msg.get("id") == self.counter:
                if msg.get("error"):
                    raise failure(msg["error"])
                return msg["result"]

    async def connect(self):
        await self.rpc("initialize", {"clientInfo": {"name": "scora", "version": "1.0.0"}})
        await self.write({"method": "initialized", "params": {}})
        account = await self.rpc("account/read", {"refreshToken": False})
        if (account.get("account") or {}).get("type") != "chatgpt":
            raise ReviewError(SIGN_IN)
        cursor = None
        while True:
            catalog = await self.rpc(
                "model/list", {"modelProvider": "openai", "limit": 100, "cursor": cursor}
            )
            for model in catalog["data"]:
                if model["model"] == MODEL and any(
                    level["reasoningEffort"] == EFFORT for level in model["supportedReasoningEfforts"]
                ):
                    return "audio" in model.get("inputModalities", [])
            cursor = catalog.get("nextCursor")
            if not cursor:
                raise ReviewError(UNAVAILABLE)

    async def start(self, folder, instructions):
        session = await self.rpc(
            "thread/start",
            {
                "ephemeral": True,
                "cwd": str(folder),
                "model": MODEL,
                "modelProvider": "openai",
                "approvalPolicy": "never",
                "sandbox": "read-only",
                "developerInstructions": instructions,
                "config": {
                    "model_reasoning_effort": EFFORT,
                    "web_search": "disabled",
                    "memories.use_memories": False,
                },
            },
        )
        if (session.get("model"), session.get("reasoningEffort"), session.get("modelProvider")) != (
            MODEL,
            EFFORT,
            "openai",
        ):
            raise ReviewError(UNAVAILABLE)
        if session["sandbox"]["type"] != "readOnly" or session["sandbox"].get("networkAccess"):
            raise ReviewError("Codex could not open a read-only session.")
        return session["thread"]["id"]

    async def check_allowance(self):
        """Never opt into credits or switch providers when a window runs out."""
        result = await self.rpc("account/rateLimits/read", {})
        limits = result.get("rateLimits") or {}
        windows = [w for w in (limits.get("primary"), limits.get("secondary")) if w]
        if not windows or any(w.get("usedPercent", 100) >= 100 for w in windows):
            raise ReviewError("Included Codex allowance cannot be confirmed. Use Local or retry later.")

    async def generate(self, thread, inputs, schema):
        self.last_tokens = None
        result = await self.rpc(
            "turn/start",
            {
                "threadId": thread,
                "model": MODEL,
                "effort": EFFORT,
                "input": inputs,
                "outputSchema": schema,
            },
        )
        turn = result["turn"]["id"]
        answer = None
        while True:
            msg = self.pending.pop(0) if self.pending else await self.read()
            params = msg.get("params", {})
            if params.get("threadId") != thread or params.get("turnId", turn) != turn:
                continue
            event = msg.get("method")
            if event == "thread/tokenUsage/updated" and params.get("turnId") == turn:
                used = ((params.get("tokenUsage") or {}).get("last") or {}).get("totalTokens")
                if type(used) is int and used >= 0:
                    self.last_tokens = used
            if event == "model/rerouted":
                raise ReviewError(UNAVAILABLE)
            if event == "error" and not params.get("willRetry"):
                raise failure(params.get("error"))
            if event == "item/completed":
                item = params["item"]
                if item["type"] == "agentMessage" and item.get("phase") in (None, "final_answer"):
                    answer = item["text"]
            if event == "turn/completed" and params["turn"]["id"] == turn:
                finished = params["turn"]
                if finished["status"] != "completed":
                    raise failure(finished.get("error"))
                if not answer:
                    raise ReviewError("Ultra completed without a review. Please retry.")
                return answer


@asynccontextmanager
async def connection():
    """One short-lived, isolated working directory per status check or review."""
    with TemporaryDirectory(prefix="scora-review-") as temp:
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                executable(),
                "app-server",
                "--forced-login-method",
                "chatgpt",
                "--disable",
                "shell_tool",
                "--disable",
                "hooks",
                "--disable",
                "apps",
                "--disable",
                "plugins",
                "--disable",
                "memories",
                cwd=temp,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=8 * 1024 * 1024,
            )
            client = Codex(proc)
            async with asyncio.timeout(20):
                audio = await client.connect()
            yield client, Path(temp), audio
        except TimeoutError:
            raise ReviewError("Codex timed out. Check your connection and retry.") from None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise ReviewError(INVALID) from None
        finally:
            if proc is not None and proc.returncode is None:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), 1.0)
                except TimeoutError:
                    if proc.returncode is None:
                        proc.kill()
                    await proc.wait()
