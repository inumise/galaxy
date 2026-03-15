#!/usr/bin/env python3
"""
Standalone runner - Use without Telegram. Run from terminal.
Usage: python run_standalone.py "Create a hello world script"
"""
import asyncio
import sys
import os

# Add parent for workspace path
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv("config.example.env")
load_dotenv(".env")

from agent import run_agent_loop


async def main():
    task = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "List files in workspace"
    
    async def on_update(msg):
        print(msg[:300] + ("..." if len(msg) > 300 else ""))
    
    print(f"Task: {task}\n")
    result = await run_agent_loop(task, on_update=on_update)
    print("\n--- Result ---\n", result)


if __name__ == "__main__":
    asyncio.run(main())
