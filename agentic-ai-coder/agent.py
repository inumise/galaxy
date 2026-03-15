"""
Agentic AI Loop - Async code generation with revision & design check
Runs until internal revision passes, then design check
"""
import json
import os
import re
from typing import Optional

from ai_providers import FallbackAI
from tools import (
    read_file,
    write_file,
    run_terminal,
    list_dir,
    search_files,
    TOOL_DESCRIPTIONS,
)

MAX_REVISIONS = int(os.getenv("MAX_REVISIONS", "10"))
SYSTEM_PROMPT = """You are an agentic AI coder. You have access to tools. 
Respond with either:
1) A JSON block for a tool call: ```json
{"tool":"tool_name","param1":"value",...}
```
2) Or text reasoning/planning.
3) When done with all work, say: DONE: <summary>
4) For revision check, say: REVISION_CHECK: <what to verify>
5) For design check, say: DESIGN_CHECK: <design review>

Tools: """ + TOOL_DESCRIPTIONS + """

Work on the user's request. Use tools. Iterate until the task is complete and passes your internal revision (code works, tests pass if applicable). Then do a design check. Only say DONE when satisfied."""


async def execute_tool(call: dict) -> str:
    """Execute a single tool call"""
    tool = call.get("tool", "")
    if tool == "read_file":
        return await read_file(call.get("path", ""))
    if tool == "write_file":
        return await write_file(call.get("path", ""), call.get("content", ""))
    if tool == "run_terminal":
        return await run_terminal(call.get("command", ""), call.get("cwd"))
    if tool == "list_dir":
        return await list_dir(call.get("path", "."))
    if tool == "search_files":
        return await search_files(call.get("pattern", "*"), call.get("path", "."))
    return f"Unknown tool: {tool}"


def extract_tool_calls(text: str) -> list[dict]:
    """Extract JSON tool calls from AI response"""
    calls = []
    for match in re.finditer(r"```json\s*([\s\S]*?)\s*```", text):
        try:
            data = json.loads(match.group(1).strip())
            if isinstance(data, dict) and "tool" in data:
                calls.append(data)
        except json.JSONDecodeError:
            pass
    return calls


def is_done(text: str) -> bool:
    return "DONE:" in text.upper() or "DONE :" in text.upper()


async def run_agent_loop(user_request: str, on_update=None) -> str:
    """
    Run agentic loop until DONE or max revisions.
    on_update: optional callback(message) for progress updates
    """
    ai = FallbackAI()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_request},
    ]
    revision_count = 0
    last_output = ""

    while revision_count < MAX_REVISIONS:
        response = await ai.complete(messages)
        last_output = response

        if on_update:
            await on_update(f"AI: {response[:500]}...")

        # Stop if providers failed (error prefix from our code)
        if response.startswith("[") or "All AI providers failed" in response:
            return response

        if is_done(response):
            return response

        tool_calls = extract_tool_calls(response)
        if tool_calls:
            all_results = []
            for call in tool_calls:
                result = await execute_tool(call)
                all_results.append(f"{call.get('tool')}: {result}")
                if on_update:
                    await on_update(f"Tool {call.get('tool')}: {result[:200]}...")
            messages.append({"role": "assistant", "content": response})
            messages.append({
                "role": "user",
                "content": "Tool results:\n" + "\n".join(all_results) + "\nContinue or say DONE: when complete."
            })
        else:
            # No tool call - maybe planning or needs follow-up
            messages.append({"role": "assistant", "content": response})
            messages.append({
                "role": "user",
                "content": "Use tools to accomplish the task, or say DONE: when complete."
            })
            revision_count += 1

    return last_output or "Max revisions reached."
