"""
Web-based IDE backend server.

Provides:
  - File browser API
  - File read/write API
  - WebSocket terminal (pty-based)
  - WebSocket for live task progress
  - Task submission API
  - Project management API

Frontend served via embedded HTML or can connect code-server.

Run: uvicorn ide_server:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import asyncio
import json
import os
import pty
import shlex
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import aiofiles
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from loguru import logger

from config import settings
from orchestrator import orchestrator
from project_manager import project_manager
from ai_providers import ai_client
from code_executor import executor


app = FastAPI(
    title="Agentic AI Code Generator IDE",
    description="Web IDE for the agentic AI coding system",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────────────────────────────────────────
# Auth (simple secret header)
# ─────────────────────────────────────────────────────────────────────────────

def check_auth(x_secret: str = ""):
    if settings.IDE_SECRET and settings.IDE_SECRET != "changeme-please":
        if x_secret != settings.IDE_SECRET:
            raise HTTPException(status_code=401, detail="Unauthorized")


# ─────────────────────────────────────────────────────────────────────────────
# Models
# ─────────────────────────────────────────────────────────────────────────────

class TaskRequest(BaseModel):
    task: str
    project_name: Optional[str] = None


class FileWriteRequest(BaseModel):
    project: str
    path: str
    content: str


class RunCodeRequest(BaseModel):
    code: str
    language: str = "python"


# ─────────────────────────────────────────────────────────────────────────────
# REST API
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/status")
async def status():
    return {
        "status": "online",
        "providers": ai_client.available_providers(),
        "running_tasks": orchestrator.get_running_tasks(),
        "projects": project_manager.list_projects(),
    }


@app.get("/api/projects")
async def list_projects():
    return {"projects": project_manager.list_projects()}


@app.post("/api/projects")
async def create_project(name: str, description: str = ""):
    project = project_manager.create_project(name, description)
    return {"name": project.name, "root": str(project.root)}


@app.get("/api/projects/{name}/tree")
async def project_tree(name: str):
    try:
        project = project_manager.load_project(name)
        tree = project_manager.get_project_tree(project)
        return {"tree": tree}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/projects/{name}/files")
async def list_files(name: str):
    try:
        project = project_manager.load_project(name)
        files = project_manager.scan_project(project)
        return {
            "files": [
                {
                    "path": path,
                    "language": pf.language,
                    "size": pf.size_bytes,
                    "lines": pf.content.count("\n"),
                }
                for path, pf in sorted(files.items())
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/projects/{name}/files/{filepath:path}")
async def read_file(name: str, filepath: str):
    try:
        project = project_manager.load_project(name)
        content = await project_manager.read_file(project, filepath)
        if content is None:
            raise HTTPException(status_code=404, detail="File not found")
        return {"path": filepath, "content": content}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.put("/api/projects/{name}/files/{filepath:path}")
async def write_file(name: str, filepath: str, body: FileWriteRequest):
    try:
        project = project_manager.load_project(name)
        await project_manager.write_file(project, filepath, body.content)
        return {"success": True, "path": filepath}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/run")
async def run_code(req: RunCodeRequest):
    result = await executor.execute(req.code, req.language)
    return {
        "success": result.success,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "exit_code": result.exit_code,
        "execution_time_ms": result.execution_time_ms,
    }


@app.get("/api/providers")
async def get_providers():
    return {"available": ai_client.available_providers()}


# ─────────────────────────────────────────────────────────────────────────────
# WebSocket: Task streaming
# ─────────────────────────────────────────────────────────────────────────────

@app.websocket("/ws/task")
async def task_websocket(websocket: WebSocket):
    await websocket.accept()
    try:
        data = await websocket.receive_json()
        task_text = data.get("task", "")
        project_name = data.get("project_name")

        if not task_text:
            await websocket.send_json({"type": "error", "message": "No task provided"})
            return

        await websocket.send_json({"type": "started", "task": task_text})

        async def progress_callback(msg: str):
            try:
                await websocket.send_json({"type": "progress", "message": msg})
            except Exception:
                pass

        task_id = str(uuid.uuid4())[:8]
        result = await orchestrator.run_task(
            task_id=task_id,
            raw_task=task_text,
            project_name=project_name,
            progress_callback=progress_callback,
        )

        await websocket.send_json({
            "type": "done",
            "status": result.status.value,
            "project": result.project_name,
            "files": result.files_created,
            "score": result.final_score,
            "iterations": result.iterations,
            "time_s": result.total_time_s,
            "summary": result.summary,
        })
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# WebSocket: Terminal (PTY)
# ─────────────────────────────────────────────────────────────────────────────

@app.websocket("/ws/terminal")
async def terminal_websocket(websocket: WebSocket):
    """Full PTY terminal over WebSocket."""
    await websocket.accept()

    # Determine working directory
    projects = project_manager.list_projects()
    cwd = str(settings.PROJECTS_DIR) if not projects else str(
        project_manager.projects_dir / projects[0]
    )

    master_fd, slave_fd = pty.openpty()

    # Start shell
    shell = os.environ.get("SHELL", "/bin/bash")
    proc = subprocess.Popen(
        [shell],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        cwd=cwd,
        env={**os.environ, "TERM": "xterm-256color"},
        close_fds=True,
    )
    os.close(slave_fd)

    stop_event = asyncio.Event()

    async def read_pty():
        loop = asyncio.get_event_loop()
        while not stop_event.is_set():
            try:
                data = await loop.run_in_executor(None, lambda: os.read(master_fd, 4096))
                if data:
                    await websocket.send_bytes(data)
            except (OSError, WebSocketDisconnect):
                break

    async def write_pty():
        while not stop_event.is_set():
            try:
                data = await websocket.receive_bytes()
                os.write(master_fd, data)
            except (OSError, WebSocketDisconnect):
                break

    try:
        await asyncio.gather(read_pty(), write_pty())
    finally:
        stop_event.set()
        proc.terminate()
        try:
            os.close(master_fd)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Embedded Web IDE
# ─────────────────────────────────────────────────────────────────────────────

IDE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Agentic AI Code Generator</title>
<style>
  :root {
    --bg: #1e1e2e; --surface: #252538; --border: #383856;
    --text: #cdd6f4; --muted: #6c7086; --accent: #89b4fa;
    --green: #a6e3a1; --red: #f38ba8; --yellow: #f9e2af;
    --purple: #cba6f7; --teal: #94e2d5;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column; }
  header { background: var(--surface); border-bottom: 1px solid var(--border); padding: 10px 20px; display: flex; align-items: center; gap: 12px; }
  header h1 { font-size: 18px; color: var(--accent); }
  .badge { background: var(--border); border-radius: 4px; padding: 2px 8px; font-size: 12px; }
  .badge.ok { background: #2d4a2d; color: var(--green); }
  .badge.err { background: #4a2d2d; color: var(--red); }
  .main { display: flex; flex: 1; overflow: hidden; }
  .sidebar { width: 260px; background: var(--surface); border-right: 1px solid var(--border); display: flex; flex-direction: column; }
  .sidebar-header { padding: 10px 14px; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 1px; border-bottom: 1px solid var(--border); }
  .file-tree { flex: 1; overflow-y: auto; padding: 8px 0; }
  .file-item { padding: 4px 14px; cursor: pointer; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .file-item:hover { background: var(--border); }
  .file-item.dir { color: var(--accent); }
  .editor-area { flex: 1; display: flex; flex-direction: column; }
  .tab-bar { background: var(--surface); border-bottom: 1px solid var(--border); display: flex; align-items: center; padding: 0 10px; gap: 4px; min-height: 36px; }
  .tab { padding: 6px 14px; font-size: 13px; cursor: pointer; border-radius: 4px 4px 0 0; }
  .tab.active { background: var(--bg); color: var(--text); }
  .editor { flex: 1; display: flex; overflow: hidden; }
  textarea#editor { flex: 1; background: var(--bg); color: var(--text); border: none; outline: none; padding: 16px; font-family: 'Cascadia Code', 'Fira Code', 'Consolas', monospace; font-size: 14px; line-height: 1.6; resize: none; tab-size: 4; }
  .bottom-panel { height: 280px; background: var(--surface); border-top: 1px solid var(--border); display: flex; flex-direction: column; }
  .panel-tabs { display: flex; border-bottom: 1px solid var(--border); }
  .panel-tab { padding: 6px 16px; font-size: 13px; cursor: pointer; color: var(--muted); }
  .panel-tab.active { color: var(--text); border-bottom: 2px solid var(--accent); }
  .panel-content { flex: 1; overflow-y: auto; padding: 10px 14px; font-family: monospace; font-size: 13px; }
  #terminal { background: #000; color: #0f0; }
  .ai-task { display: flex; gap: 8px; padding: 10px 14px; border-top: 1px solid var(--border); }
  .ai-task input { flex: 1; background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 8px 12px; border-radius: 6px; font-size: 14px; }
  .ai-task input:focus { outline: none; border-color: var(--accent); }
  button { background: var(--accent); color: var(--bg); border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 600; }
  button:hover { opacity: 0.85; }
  button.secondary { background: var(--border); color: var(--text); }
  .progress-line { padding: 2px 0; color: var(--muted); }
  .progress-line.done { color: var(--green); }
  .progress-line.err { color: var(--red); }
  #project-select { background: var(--surface); border: 1px solid var(--border); color: var(--text); padding: 4px 8px; border-radius: 4px; font-size: 13px; }
</style>
</head>
<body>
<header>
  <h1>🤖 Agentic AI</h1>
  <select id="project-select" onchange="switchProject(this.value)"><option value="">Select project...</option></select>
  <button class="secondary" onclick="createProject()">+ New Project</button>
  <div id="provider-badges"></div>
</header>
<div class="main">
  <div class="sidebar">
    <div class="sidebar-header">Files</div>
    <div class="file-tree" id="file-tree">
      <div class="file-item" style="color:var(--muted)">No project selected</div>
    </div>
  </div>
  <div class="editor-area">
    <div class="tab-bar">
      <div class="tab active" id="current-tab">untitled</div>
      <div style="flex:1"></div>
      <button class="secondary" style="margin:4px" onclick="saveFile()">Save</button>
      <button class="secondary" style="margin:4px" onclick="runCurrentFile()">▶ Run</button>
    </div>
    <div class="editor">
      <textarea id="editor" placeholder="// Select a file or let AI generate code...&#10;// Type your task in the AI box below and press Enter"></textarea>
    </div>
    <div class="bottom-panel">
      <div class="panel-tabs">
        <div class="panel-tab active" onclick="switchPanel('ai')">🤖 AI Tasks</div>
        <div class="panel-tab" onclick="switchPanel('output')">📋 Output</div>
        <div class="panel-tab" onclick="switchPanel('terminal')">💻 Terminal</div>
      </div>
      <div class="panel-content" id="panel-ai">
        <div id="ai-log"></div>
      </div>
      <div class="panel-content" id="panel-output" style="display:none"></div>
      <div class="panel-content" id="panel-terminal" style="display:none;background:#000;color:#0f0;font-family:monospace"></div>
      <div class="ai-task">
        <input id="task-input" type="text" placeholder="Describe what you want to build or change... (Enter to submit)"
               onkeydown="if(event.key==='Enter')submitTask()">
        <button onclick="submitTask()">Generate</button>
      </div>
    </div>
  </div>
</div>
<script>
const API = '';
let currentProject = null;
let currentFile = null;
let taskWs = null;
let termWs = null;

async function init() {
  const res = await fetch(`${API}/api/status`);
  const data = await res.json();
  const badges = document.getElementById('provider-badges');
  data.providers.forEach(p => {
    badges.innerHTML += `<span class="badge ok">${p}</span>`;
  });
  if (!data.providers.length) {
    badges.innerHTML = '<span class="badge err">No AI providers!</span>';
  }
  const sel = document.getElementById('project-select');
  data.projects.forEach(p => {
    sel.innerHTML += `<option value="${p}">${p}</option>`;
  });
}

async function switchProject(name) {
  if (!name) return;
  currentProject = name;
  await loadFileTree(name);
}

async function loadFileTree(project) {
  const res = await fetch(`${API}/api/projects/${project}/files`);
  const data = await res.json();
  const tree = document.getElementById('file-tree');
  tree.innerHTML = '';
  if (!data.files || !data.files.length) {
    tree.innerHTML = '<div class="file-item" style="color:var(--muted)">No files yet</div>';
    return;
  }
  data.files.forEach(f => {
    const el = document.createElement('div');
    el.className = 'file-item';
    el.textContent = '📄 ' + f.path;
    el.onclick = () => openFile(project, f.path);
    tree.appendChild(el);
  });
}

async function openFile(project, path) {
  const res = await fetch(`${API}/api/projects/${project}/files/${path}`);
  const data = await res.json();
  document.getElementById('editor').value = data.content;
  document.getElementById('current-tab').textContent = path;
  currentFile = path;
}

async function saveFile() {
  if (!currentProject || !currentFile) return;
  const content = document.getElementById('editor').value;
  await fetch(`${API}/api/projects/${currentProject}/files/${currentFile}`, {
    method: 'PUT',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({project: currentProject, path: currentFile, content})
  });
  addAILog('✅ Saved: ' + currentFile, 'done');
}

async function runCurrentFile() {
  const code = document.getElementById('editor').value;
  if (!code) return;
  const ext = currentFile ? currentFile.split('.').pop() : 'py';
  const langMap = {py:'python', js:'javascript', ts:'typescript', sh:'bash'};
  const lang = langMap[ext] || 'python';
  const res = await fetch(`${API}/api/run`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code, language: lang})
  });
  const data = await res.json();
  switchPanel('output');
  document.getElementById('panel-output').innerHTML =
    `<pre style="color:${data.success?'var(--green)':'var(--red)'}">` +
    `Exit: ${data.exit_code} | ${data.execution_time_ms?.toFixed(0)}ms\n\n` +
    (data.stdout || '') + (data.stderr ? '\\nSTDERR:\\n' + data.stderr : '') +
    '</pre>';
}

function submitTask() {
  const input = document.getElementById('task-input');
  const task = input.value.trim();
  if (!task) return;
  input.value = '';
  switchPanel('ai');
  addAILog('📋 Task: ' + task, '');

  if (taskWs) { taskWs.close(); }
  taskWs = new WebSocket(`ws://${location.host}/ws/task`);
  taskWs.onopen = () => {
    taskWs.send(JSON.stringify({task, project_name: currentProject}));
  };
  taskWs.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'progress') {
      addAILog(msg.message, '');
    } else if (msg.type === 'done') {
      addAILog(`✅ Done! Score: ${(msg.score*100).toFixed(0)}% | ${msg.iterations} iterations | ${msg.time_s?.toFixed(1)}s`, 'done');
      if (msg.project && !currentProject) {
        currentProject = msg.project;
        document.getElementById('project-select').innerHTML += `<option value="${msg.project}" selected>${msg.project}</option>`;
      }
      if (currentProject) loadFileTree(currentProject);
    } else if (msg.type === 'error') {
      addAILog('❌ ' + msg.message, 'err');
    }
  };
}

function addAILog(msg, cls) {
  const log = document.getElementById('ai-log');
  const el = document.createElement('div');
  el.className = 'progress-line ' + (cls || '');
  el.textContent = msg;
  log.appendChild(el);
  log.scrollTop = log.scrollHeight;
}

function switchPanel(name) {
  ['ai', 'output', 'terminal'].forEach(p => {
    document.getElementById('panel-'+p).style.display = p===name ? '' : 'none';
    document.querySelectorAll('.panel-tab')[['ai','output','terminal'].indexOf(p)].classList.toggle('active', p===name);
  });
  if (name === 'terminal' && !termWs) initTerminal();
}

function initTerminal() {
  const term = document.getElementById('panel-terminal');
  termWs = new WebSocket(`ws://${location.host}/ws/terminal`);
  termWs.binaryType = 'arraybuffer';
  termWs.onmessage = (e) => {
    const text = new TextDecoder().decode(e.data);
    term.textContent += text;
    term.scrollTop = term.scrollHeight;
  };
  term.onkeydown = (e) => {
    if (termWs.readyState === WebSocket.OPEN) {
      termWs.send(new TextEncoder().encode(e.key === 'Enter' ? '\\n' : e.key));
    }
  };
  term.tabIndex = 0;
  term.focus();
}

async function createProject() {
  const name = prompt('Project name:');
  if (!name) return;
  const desc = prompt('Description (optional):') || '';
  await fetch(`${API}/api/projects?name=${encodeURIComponent(name)}&description=${encodeURIComponent(desc)}`, {method:'POST'});
  const sel = document.getElementById('project-select');
  sel.innerHTML += `<option value="${name}">${name}</option>`;
  sel.value = name;
  switchProject(name);
}

init();
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def serve_ide():
    return HTMLResponse(content=IDE_HTML)


@app.get("/health")
async def health():
    return {"status": "ok", "time": time.time()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.IDE_HOST, port=settings.IDE_PORT)
