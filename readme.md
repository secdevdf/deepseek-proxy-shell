<div align="center">

# 🍍 DSP — DeepSeekProxy

**A personal HTTP API + interactive CLI for [chat.deepseek.com](https://chat.deepseek.com)**  
Keep your login, index your chats, resume any conversation. One user, many chats.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-1.44%2B-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)](#-requirements)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](#-license)

</div>

---

## 📑 Table of Contents

- [✨ What is this?](#-what-is-this)
- [🏗️ Architecture](#️-architecture)
- [📋 Requirements](#-requirements)
- [🚀 Setup](#-setup)
- [▶️ How to run](#️-how-to-run)
- [💬 Interactive mode (REPL)](#-interactive-mode-repl)
- [📖 `ia.py` Reference](#-iapy-reference)
- [🔌 HTTP API Reference](#-http-api-reference)
- [🗂️ Generated files](#️-generated-files)
- [🔧 Troubleshooting](#-troubleshooting)
- [⚙️ Fine-tuning `api.py`](#️-fine-tuning-apipy)
- [🔐 Security & Privacy](#-security--privacy)
- [🧠 How it works internally](#-how-it-works-internally)
- [💡 Pro tips](#-pro-tips)
- [📌 Daily workflow cheat sheet](#-daily-workflow-cheat-sheet)
- [✅ Quick start checklist](#-quick-start-checklist)

---

## ✨ What is this?

DSP — **DeepSeekProxy** — is a small, personal toolkit that lets you talk to
[chat.deepseek.com](https://chat.deepseek.com) programmatically.

It's made of **two files**:

| File | Role |
|:----:|:-----|
| `api.py` | FastAPI server that drives a Chrome instance via CDP (Playwright) and exposes HTTP endpoints. |
| `ia.py` | CLI client **+** interactive REPL. This is what you use day-to-day. |

`api.py` launches Chrome with remote debugging (CDP), logs you into DeepSeek
**once**, and from then on serves requests from `ia.py` (or any HTTP client).

> [!NOTE]
> **Data model:** one user only. Each conversation is identified by its
> **`chat_id`** — the UUID DeepSeek puts in the URL
> (e.g. `2b2bc54a-40bf-481d-85b3-63624043c70b`).  
> The API also tracks the **active chat** (last one opened or used) and falls
> back to it whenever you don't pass `--session`.

### 🎯 What you can do

- 💬 **Chat with DeepSeek** from your terminal (one-shot or interactive).
- 🗂️ **Resume any conversation** by UUID or full URL.
- 🆕 **Force a new conversation** with a single flag.
- 📂 **Browse your files** with built-in `/ls`, `/cat`, `/head`, `/tail`, `/cd`.
- 🧬 **Inject file contents into prompts** with `$(cat file.txt)` or `< file`.
- 🔄 **Auto-track active chat** so `python ia.py "hi"` just works.
- 🎨 **Pretty, colored, spinner-animated** output in the terminal.
- 🔒 **Sandboxed interpolation** — only internal commands, never OS shell.
- 🌐 **HTTP API** you can call from anything (Node, Python `requests`, curl…).

---

## 🏗️ Architecture

```
┌──────────────────┐          HTTP          ┌─────────────────────────────┐
│   ia.py (CLI)    │ ─────────────────────► │  api.py (FastAPI :8000)     │
│  interactive +   │ ◄───────────────────── │                             │
│    one-shot      │        JSON            │  ┌───────────────────────┐  │
└──────────────────┘                        │  │ Playwright + CDP      │  │
                                            │  │  └─► Chrome (:9222)   │  │
                                            │  └──────────┬────────────┘  │
                                            │             │               │
                                            │  ┌──────────▼────────────┐  │
                                            │  │ _dsp_data/chats.json  │  │
                                            │  │ _dsp_data/profile/    │  │
                                            │  └───────────────────────┘  │
                                            └────────────┬────────────────┘
                                                         │
                                                         ▼
                                            https://chat.deepseek.com
```

| Layer | Responsibility |
|:------|:---------------|
| **`ia.py`** | Client. Reads your input, expands `$(...)` / `< file`, sends JSON to the API. Runs the REPL. Pretty-prints responses. |
| **`api.py`** | Server. Manages a single Chrome tab via Playwright/CDP. Exposes `/send`, `/open`, `/chats`, `/health`, `/reset`, `/resolve`. Maintains the local chat index. |
| **`_dsp_data/`** | Persisted state: `chats.json` (index), `chrome_profile/` (login cookies), `_temp/` (local temp). |

---

## 📋 Requirements

| Requirement | Notes |
|:------------|:------|
| **Windows 10/11** | The script uses `tasklist` and Windows-specific `subprocess` flags. Linux/macOS porting is possible but not tested. |
| **Python 3.11+** | Uses modern type hints (`str \| None`, `tuple[...]`). |
| **Google Chrome** | Default path: `C:\Program Files\Google\Chrome\Application\chrome.exe`. Override with `CHROME_EXE` in `api.py`. |
| **UTF-8 terminal** | Windows Terminal recommended. PowerShell 5.1 works — see [Troubleshooting → Broken accents](#broken-accents-ã©-ãº-in-the-terminal). |

---

## 🚀 Setup

### 1️⃣ Create and activate the virtual environment

In **PowerShell**, inside the project folder:

```powershell
# Create the venv
python -m venv venv

# Activate (PowerShell)
.\venv\Scripts\Activate.ps1
```

> [!WARNING]
> If you get `execution of scripts is disabled`, run once:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```
> Then try activating again.

When active, the prompt shows `(venv)` at the start:

```text
(venv) PS C:\Users\gabri\OneDrive\Documentos\DEEPTRICK>
```

If you're using **CMD** instead of PowerShell:

```cmd
venv\Scripts\activate.bat
```

To **deactivate**:

```powershell
deactivate
```

### 2️⃣ Install dependencies

```powershell
pip install -r requirements.txt
```

### 3️⃣ Install Playwright's Chromium (once)

Playwright needs its own browser binaries (used when CDP isn't available). Run once:

```powershell
playwright install chromium
```

> [!NOTE]
> This downloads ~150 MB into `%USERPROFILE%\AppData\Local\ms-playwright`.
> You don't need to repeat it.

---

## ▶️ How to run

### Step 1 — Start the API

In one terminal:

```powershell
# (venv activated)
uvicorn api:app --host 127.0.0.1 --port 8000
```

Expected output the first time:

```text
[ROBO] Dados em:  ...\_dsp_data
[ROBO] Perfil:    ...\_dsp_data\chrome_profile
[ROBO] Índice:    ...\_dsp_data\chats.json
[ROBO] Chats no índice: 0
[ROBO] Chrome iniciado. PID=...
[ROBO] Sessão conectada. URL atual: https://chat.deepseek.com/
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8000
```

On the **first run**, Chrome opens and asks you to **log in to DeepSeek**.
Log in through that Chrome window — the cookie is stored in
`_dsp_data\chrome_profile\` and you **won't have to log in again** unless
DeepSeek invalidates the session.

Leave this terminal running. **Don't close it.**

> [!CAUTION]
> **Golden rule:** while the API is running, **never open Chrome through the
> regular icon/shortcut**. It will steal the CDP slot and the API loses the
> connection. If that happens:
> ```powershell
> taskkill /IM chrome.exe /F
> ```
> and call the API again (`python ia.py --health` or any `--prompt`).

### Step 2 — Use the `ia.py` client

In **another** terminal (with the venv activated):

```powershell
# First test: brand-new conversation
python ia.py --prompt "Explain CDP in 3 lines" --new

# Continue in the same one (no --session → uses the active chat)
python ia.py --prompt "And in Playwright, how does it work?"

# Status
python ia.py --health

# List saved conversations
python ia.py --chats
```

Done. 🎉

### Step 3 — Enter the interactive REPL (optional, but awesome)

```powershell
python ia.py
```

Inside the REPL you can chat, switch conversations, browse files, pipe file
contents into prompts, and more. See [Interactive mode](#-interactive-mode-repl)
below.

---

## 💬 Interactive mode (REPL)

Run `python ia.py` with **no arguments** (or `-i`) to enter the REPL.

```text
DEEPTRICK (10ea7cb2…)»
```

The prompt has three parts:

| Part | Meaning |
|:-----|:--------|
| `DEEPTRICK` | Name of the current working directory (updates after `/cd`) |
| `(10ea7cb2…)` | Current session — truncated `chat_id`, or `nova conversa` when `/new` is armed, or `ativo` when no session is set |
| `»` | Input arrow |

Anything you type that **doesn't start with `/`** is sent as a prompt to DeepSeek.

### 🤖 Chat commands

| Command | Description |
|:--------|:------------|
| `/chats` | List saved conversations (`*` = active) |
| `/open <uuid\|url>` | Open that conversation and mark it as active |
| `/use <uuid\|url>` | Alias of `/open` |
| `/session <uuid\|url>` | Same as `/open` (switches session) |
| `/new` | Arm the "new conversation" flag — the **next message** opens a fresh chat |
| `/new <prompt>` | Open a new conversation and **send** `<prompt>` right away |
| `/reset <uuid\|url>` | Remove from the local index |
| `/where` | Show the active chat (index + current URL in Chrome) |
| `/health` | API status |
| `/help` | Command list |
| `/clear` | Clear the terminal screen |
| `/sair` | Exit (also accepts `sair`, `exit`, `quit`) |

### 📂 Mini-shell (file commands)

| Command | Description |
|:--------|:------------|
| `/ls [path]` | List files and folders (add `-a` for hidden files) |
| `/cat <file> [-n] [-m N]` | Show file content (`-n` numbers lines; `-m N` limits to first N lines) |
| `/head <file> [N]` | First N lines (default 10, numbered) |
| `/tail <file> [N]` | Last N lines (default 10, numbered) |
| `/pwd` | Show current working directory |
| `/cd [path]` | Change working directory (`cd`, `cd ..`, `cd C:\Users\...`, no arg = home) |

### 🧬 Prompt interpolation (`$(...)` and `` `...` ``)

Before sending a prompt to DeepSeek, `ia.py` expands **internal** commands
inside `$(...)` or backticks:

| Syntax | Effect |
|:-------|:-------|
| `$(cat file.txt)` | Inject the **raw** file content (no banner, no colors) |
| `$(ls)` | Inject the directory listing |
| `$(head file.txt 20)` | Inject the first 20 lines (numbered) |
| `$(tail file.txt 20)` | Inject the last 20 lines (numbered) |
| `$(pwd)` | Inject the current directory path |
| `` `cat file.txt` `` | Same as `$(cat file.txt)` (backtick syntax) |

> [!IMPORTANT]
> **Only internal commands are allowed** inside `$(...)`: `cat`, `ls`, `head`,
> `tail`, `pwd`. Anything else (like `rm`, `curl`, `powershell`) is **blocked**
> — so a malicious prompt copied from the web can't execute OS commands via
> interpolation. This is a deliberate safety choice.

**Examples:**

```text
DEEPTRICK (10ea7cb2…)» explain $(cat requirements.txt)
  ↳ expandido: $(cat requirements.txt) -> 80 chars
⠋ aguardando resposta do DeepSeek... (2.8s)

════════════════════════════════════════════════════════════
  requirements.txt explained - DeepSeek
  cid: 10ea7cb2-...
════════════════════════════════════════════════════════════

The file requirements.txt lists the project dependencies:
fastapi, uvicorn, pydantic, playwright...
```

```text
DEEPTRICK (10ea7cb2…)» compare $(head api.py 30) with $(head ia.py 30)
```

```text
DEEPTRICK (10ea7cb2…)» explain what's inside $(ls)
```

### 🪄 File pipe (`< file`)

A shortcut for injecting a file as context:

| Syntax | Effect |
|:-------|:-------|
| `summarize < ia.py` | Reads `ia.py` and appends its content as context |

The file is wrapped with clear markers so the AI knows where the content starts
and ends:

```text
--- conteúdo de ia.py ---
<file content>
--- fim de ia.py ---
```

**Examples:**

```text
DEEPTRICK (10ea7cb2…)» summarize < ia.py
DEEPTRICK (10ea7cb2…)» what does < api.py do?
DEEPTRICK (10ea7cb2…)» refactor < old_code.py and < new_code.py
```

> [!TIP]
> Files larger than **2 MB** are truncated to the first 1000 lines (with a
> warning printed as `↳`).

### 🎨 Combining features

You can mix commands, interpolation, pipes and `/new` freely:

```text
DEEPTRICK (10ea7cb2…)» /new explain $(cat README.md)
DEEPTRICK (10ea7cb2…)» /cd C:\Users\gabri\Desktop
Desktop (10ea7cb2…)» summarize < notes.md
Desktop (10ea7cb2…)» /open b8b1b7d5-cd75-465f-b41c-dd64d6da7a53
Desktop (b8b1b7d5…)» where were we?
Desktop (b8b1b7d5…)» /sair
```

---

## 📖 `ia.py` Reference

```text
python ia.py [OPTIONS] [PROMPT_POSITIONAL]
```

### 🎯 One-shot mode

| Argument | Short | Description |
|:---------|:------|:------------|
| `--prompt TEXT` | `-p TEXT` | Text to send. Can also be given as a **positional** argument (`python ia.py "hello"`). |
| `--session UUID_OR_URL` | `-s UUID_OR_URL` | Specific chat. Accepts the **UUID** (`2b2bc54a-...`) or the **full URL**. **Without this**, uses the active chat (if any) or the currently open tab. |
| `--new` | `-n` | **Force a new conversation:** navigates to `https://chat.deepseek.com/`, sends the prompt, and saves the new `chat_id` (which becomes active). |
| `--json` | — | Raw JSON output (good for pipes/scripts). |
| `--raw` | — | Prints **only the answer** (no header/footer). |

### 🔍 Query modes (no prompt needed)

| Argument | Description |
|:---------|:------------|
| `--chats` | List all saved conversations (most recent first). The `*` marks the **active chat**. |
| `--health` | API status (session started? CDP ok? logged in? current URL? active chat? chat count?). |
| `--open UUID_OR_URL` | **Navigate** the current tab to that conversation (no prompt sent) and **mark it as active**. |
| `--resolve UUID_OR_URL` | Diagnostic: shows how the API interprets a `--session`. Useful for debugging. |
| `--reset UUID_OR_URL` | Remove the conversation from the local index (does **not** delete it on DeepSeek). |

### 🌍 Environment variables

| Variable | Default | Description |
|:---------|:--------|:------------|
| `DSP_API` | `http://localhost:8000` | API base URL. Useful if you change the host/port of `uvicorn`. |
| `DSP_NO_COLOR` | *(unset)* | Set to `1` to disable ANSI colors. Auto-disabled when output isn't a TTY. |

### 🧪 Examples

```powershell
# New conversation
python ia.py --prompt "List 3 git commands" --new

# New conversation (shortcut)
python ia.py -p "List 3 git commands" -n

# Continue in the active chat (last opened/sent)
python ia.py --prompt "Explain rebase"

# Continue in the active chat (positional prompt)
python ia.py "Explain rebase"

# Jump to a specific chat by UUID
python ia.py --prompt "Continue here" --session 2b2bc54a-40bf-481d-85b3-63624043c70b

# Jump to a specific chat by URL
python ia.py --prompt "Continue here" --session https://chat.deepseek.com/a/chat/s/2b2bc54a-40bf-481d-85b3-63624043c70b

# Just open (no prompt), marking as active
python ia.py --open 2b2bc54a-40bf-481d-85b3-63624043c70b

# Then continue in it without --session
python ia.py --prompt "where were we?"

# List conversations
python ia.py --chats

# Status
python ia.py --health

# Raw answer only (for pipes)
python ia.py --prompt "Generate a JSON" --raw > answer.txt

# Full JSON output
python ia.py --prompt "..." --json

# Remove from local index
python ia.py --reset 2b2bc54a-40bf-481d-85b3-63624043c70b

# Resolution diagnostic
python ia.py --resolve 2b2bc54a-40bf-481d-85b3-63624043c70b
```

---

## 🔌 HTTP API Reference

Use `api.py` from **any** client (Node, Python `requests`, curl, Postman, another
script). The endpoints are:

### `POST /send`

Send a prompt.

**Body:**

```json
{
  "prompt": "Explain CDP in 3 lines",
  "session": "2b2bc54a-40bf-481d-85b3-63624043c70b",
  "new": false,
  "timeout": 180.0,
  "stability": 3.0
}
```

| Field | Type | Default | Description |
|:------|:----:|:-------:|:------------|
| `prompt` | string | **required** | Text to send. |
| `session` | string \| null | `null` | UUID or URL of the chat. `null` = use active chat / current tab. |
| `new` | bool | `false` | If `true`, forces a new conversation (navigates to `URL_HOME`). |
| `timeout` | float | `180.0` | Max seconds waiting for the answer. |
| `stability` | float | `3.0` | Seconds with no DOM change to consider the answer "done". |

**Response (200):**

```json
{
  "chat_id": "2b2bc54a-40bf-481d-85b3-63624043c70b",
  "url": "https://chat.deepseek.com/a/chat/s/2b2bc54a-40bf-481d-85b3-63624043c70b",
  "titulo": "CDP 3 lines - DeepSeek",
  "resposta": "...markdown...",
  "resposta_plana": "...plain text..."
}
```

**Error codes:**

| Code | Meaning |
|:----:|:--------|
| `401` | Not logged in / message box not found. |
| `400` | Invalid `session` (neither UUID nor URL). |
| `500` | Internal error (e.g. failed to capture `chat_id`). |
| `502` | Navigation failure. |
| `503` | Chrome is open without CDP / couldn't start. |
| `504` | Timeout waiting for DeepSeek's answer. |

### `POST /open`

Open a conversation (no prompt) and mark it as active.

**Body:**

```json
{ "session": "2b2bc54a-40bf-481d-85b3-63624043c70b" }
```

**Response:**

```json
{ "chat_id": "...", "url": "...", "titulo": "..." }
```

### `POST /reset`

Remove a conversation from the local index.

**Body:**

```json
{ "session": "2b2bc54a-40bf-481d-85b3-63624043c70b" }
```

**Response:**

```json
{ "ok": true, "chat_id": "..." }
```

### `GET /chats`

List all saved conversations, marking the active one.

**Response:**

```json
{
  "chats": [
    {
      "chat_id": "...",
      "url": "...",
      "titulo": "...",
      "criado_em": "2026-12-26T00:03:01",
      "ultimo_uso": "2026-12-26T00:05:22",
      "ativo": true
    }
  ],
  "ativo": "2b2bc54a-40bf-481d-85b3-63624043c70b"
}
```

### `GET /health`

General status.

**Response:**

```json
{
  "started": true,
  "cdp_ok": true,
  "page_url": "https://chat.deepseek.com/a/chat/s/...",
  "logado": true,
  "ativo": "2b2bc54a-...",
  "chats": 4
}
```

### `GET /resolve?session=<uuid|url>`

Diagnostic: shows how the API interprets a `--session`.

**Response:**

```json
{
  "session_recebido": "2b2bc54a-...",
  "chat_id_resolvido": "2b2bc54a-...",
  "encontrado_no_indice": true,
  "entry": { "chat_id": "...", "url": "...", "titulo": "...", ... }
}
```

---

## 🗂️ Generated files

After running, the project has:

```text
DEEPTRICK/
├── api.py                 # FastAPI server
├── ia.py                  # CLI client
├── requirements.txt       # dependencies
├── README.md              # this file
├── venv/                  # virtual environment (created by you)
└── _dsp_data/             # API data (created automatically)
    ├── chats.json         # index: chat_id -> {url, titulo, ...}
    ├── chrome_profile/    # persistent Chrome profile (cookies/login)
    └── _temp/             # local temp directory
```

### `chats.json` format

```json
{
  "chats": {
    "2b2bc54a-40bf-481d-85b3-63624043c70b": {
      "chat_id": "2b2bc54a-40bf-481d-85b3-63624043c70b",
      "url": "https://chat.deepseek.com/a/chat/s/2b2bc54a-40bf-481d-85b3-63624043c70b",
      "titulo": "CDP 3 lines - DeepSeek",
      "criado_em": "2026-12-25T21:29:28",
      "ultimo_uso": "2026-12-25T23:47:12"
    }
  },
  "ativo": "2b2bc54a-40bf-481d-85b3-63624043c70b"
}
```

- 🗑️ **Delete `chats.json`** → the index starts fresh (nothing is deleted on
  DeepSeek; you only lose the local list).
- 🗑️ **Delete `chrome_profile/`** → you'll need to log in to DeepSeek again.

---

## 🔧 Troubleshooting

### ❌ `Chrome está aberto SEM CDP`

A regular Chrome is already running. Kill them all and call the API again:

```powershell
taskkill /IM chrome.exe /F
python ia.py --health
```

### ❌ `Chrome não abriu CDP na porta 9222`

Something is blocking the port. Steps:

1. Kill all Chromes: `taskkill /IM chrome.exe /F`
2. Open Chrome manually with CDP:
   ```powershell
   & "C:\Program Files\Google\Chrome\Application\chrome.exe" `
     --remote-debugging-port=9222 `
     --user-data-dir="C:\path\to\_dsp_data\chrome_profile" `
     --no-first-run --no-default-browser-check
   ```
3. Confirm CDP is up:
   ```powershell
   irm http://127.0.0.1:9222/json/version
   ```
4. Log in to DeepSeek in the window that opened.
5. Call the API again (`python ia.py --health`).

### ❌ `Caixa de mensagem não encontrada`

You're not logged in. Log in through the Chrome window the API opened.

### ❌ `Não consegui falar com http://localhost:8000`

The API isn't running. Start it with:

```powershell
uvicorn api:app --host 127.0.0.1 --port 8000
```

### 🔤 Broken accents (`Ã©`, `Ãº`...) in the terminal

The API already sends `charset=utf-8` in every JSON response. If the problem
appears, it's the **terminal**. Fix it in PowerShell:

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
```

Or use **Windows Terminal** (already UTF-8 by default). `ia.py` decodes
responses as UTF-8 explicitly, so it **should** display correctly even in
PowerShell 5.1.

### 🔒 `PermissionError` when creating `_dsp_data`

Run the terminal **as administrator**, or move the project to a folder where
you have full permissions (outside `AppData`, outside a network path).

### 🔓 DeepSeek logged you out

The API returns `401` with *"Faça login no DeepSeek..."*. Open the Chrome window
controlled by the API, log in, and keep going. The cookie stays saved in
`_dsp_data/chrome_profile/`.

### 🚫 `--session` rejects `"user1"`

Logical IDs don't exist anymore. `--session` only accepts **UUID** or **URL**.
The "active chat" replaces the old `default`:

```powershell
python ia.py "hello"   # uses the last chat opened/sent
```

### 🖼️ The `$(cat file)` prompt shows a banner (`┌── ... └`)

Fixed in the current version. `cat`, `head` and `tail` inside `$(...)` read
files **raw** (`_ler_arquivo_cru`) — no banner, no ANSI colors. The `/cat`
**command** in the REPL still prints the pretty banner, because that's for
human eyes only. If you see a banner inside `$()`, make sure you're on the
latest `ia.py` (the one where `_executar_comando_interno` special-cases `cat`,
`head`, `tail`).

---

## ⚙️ Fine-tuning `api.py`

At the top of `api.py`, under **CONFIG**:

| Constant | Default | Purpose |
|:---------|:--------|:--------|
| `CHROME_EXE` | `C:\Program Files\Google\Chrome\Application\chrome.exe` | Chrome path. Adjust if yours is elsewhere (e.g. `Program Files (x86)`). |
| `CDP_PORT` | `9222` | CDP port. Change if in use. |
| `URL_HOME` | `https://chat.deepseek.com/` | Home page used by `--new`. |
| `ANSWER_SEL` | `.ds-assistant-message-main-content` | CSS selector for the answer. If DeepSeek changes the layout, add the new one in `ANSWER_FALLBACKS`. |
| `POLL_MS` | `500` | DOM polling interval (ms). |
| `RESP_TIMEOUT` | `180.0` | Default response timeout (s). |
| `STABILITY_SECS` | `3.0` | Seconds without DOM change to consider the answer done. |
| `CDP_WAIT_SECS` | `40` | How long to wait for CDP when launching Chrome. |
| `NAV_WAIT_SECS` | `20` | How long to wait for a page load when navigating. |

---

## 🔐 Security & Privacy

> [!WARNING]
> This is a **personal tool**. Read carefully before exposing it.

- **Everything is local.** The API listens only on `127.0.0.1` (localhost).
  Nothing leaves your machine except the traffic to `chat.deepseek.com`.
- **Cookies/login** live in `_dsp_data/chrome_profile/`. Treat that folder as
  credentials.
- **If you expose the API to a network**, add authentication (e.g. a middleware
  checking `Authorization: Bearer <token>`). It doesn't have any today.
- **`$(...)` interpolation is sandboxed** to internal commands (`cat`, `ls`,
  `head`, `tail`, `pwd`). It does **not** execute shell commands from the OS.
  So even if a malicious prompt includes `$(rm -rf /)`, it is blocked.
- **Not for production use** with sensitive data — the API is a personal wrapper
  around your DeepSeek login.

---

## 🧠 How it works internally

```text
ia.py ──HTTP──► api.py (FastAPI, port 8000)
                    │
                    ├── manages one Chrome via Playwright/CDP (port 9222)
                    │     └── single tab: context.pages[0]
                    │
                    ├── local index at _dsp_data/chats.json
                    │     └── chat_id -> {url, titulo, ...} + ativo
                    │
                    └── on /send:
                          ├── if new=true         -> navigate to URL_HOME
                          ├── if session=<uuid>   -> navigate to /a/chat/s/<uuid>
                          ├── if session=null and ativo -> navigate to the active URL
                          └── otherwise           -> use the current tab
                          then: type the prompt, wait for the answer
                                (DOM polling for stability),
                                extract Markdown from the DOM,
                                save chat_id/url/title in the index.
```

The `EXTRACT_JS` (JavaScript injected into the DOM) converts the answer HTML
into Markdown, preserving headings, lists, tables, code blocks with language
detection, etc.

On the client side, `ia.py` runs a **preprocessing pipeline** before calling
`/send`:

1. **`$(...)` / `` `...` `` interpolation** — expands internal commands
   (`cat`, `ls`, `head`, `tail`, `pwd`) into the prompt text.
2. **`< file` pipes** — reads the file and appends its content with markers.

Only after that does the prompt go over the wire. That's why
`explain $(cat requirements.txt)` reaches the API as plain text with the file
contents already inlined — the API doesn't need to know about interpolation.

---

## 💡 Pro tips

- **Never open Chrome normally while the API is running.** If you need to
  interact with DeepSeek manually, use the Chrome window the API controls.
- **Pipe a file once, ask many questions**: `summarize < notes.md` → then
  follow-ups without re-sending the file.
- **`$(head)` / `$(tail)` number lines** — the AI uses line numbers when
  referencing code, which makes the answers much more precise.
- **Combine with `/new`**: `/new explain $(cat api.py)` sends a fresh-chat
  prompt with the file inlined, so you get a clean analysis without polluting
  another conversation.
- **`--raw` + redirect**: `python ia.py --prompt "..." --raw > out.txt` gives
  you just the answer, perfect for scripts.
- **`--json`**: parseable output, use it from Python/Node.

---

## 📌 Daily workflow cheat sheet

```powershell
# 1. Activate the venv (once per terminal)
.\venv\Scripts\Activate.ps1

# 2. Start the API (leave running)
uvicorn api:app --host 127.0.0.1 --port 8000

# 3. In another terminal (venv activated), use the client
python ia.py --prompt "Explain X" --new
python ia.py "Continue in the same chat"
python ia.py --prompt "And in chat Y?" --session 2b2bc54a-40bf-481d-85b3-63624043c70b
python ia.py --chats
python ia.py --health

# 4. Or enter the REPL for a full session
python ia.py
```

### Inside the REPL (quick recap)

```text
/help                         → list everything
/chats                        → list chats
/open <uuid|url>              → switch chat
/new <prompt>                 → new chat + send
/ls                           → list files
/cat api.py -n -m 20          → show first 20 lines numbered
explain $(cat api.py)         → inject file content into prompt
summarize < api.py            → pipe file as context
/clear                        → clear screen
/sair                         → exit
```

---

## ✅ Quick start checklist

- [ ] **Create venv** → `python -m venv venv`
- [ ] **Activate venv** → `.\venv\Scripts\Activate.ps1` (or `.bat` in CMD)
- [ ] **Install deps** → `pip install -r requirements.txt`
- [ ] **Download Playwright Chromium** → `playwright install chromium`
- [ ] **Start the API** → `uvicorn api:app --host 127.0.0.1 --port 8000`
- [ ] **Log in** to DeepSeek in the Chrome window that opened (first time only)
- [ ] **Use the CLI** → `python ia.py --prompt "..." --new`
- [ ] **(Optional) Enter REPL** → `python ia.py`

---

## 📄 `requirements.txt`

```txt
fastapi>=0.110.0
uvicorn[standard]>=0.29.0
pydantic>=2.6.0
playwright>=1.44.0
```

> **Why these:**
> - `fastapi` — the web framework (`@app.post("/send")`, etc.)
> - `uvicorn[standard]` — the ASGI server that runs FastAPI. The `[standard]`
>   extra pulls in faster event loop/HTTP parsing (uvloop/httptools); works
>   without it too, just slower.
> - `pydantic` — request model validation (`SendReq`, `OpenReq`). It's a FastAPI
>   dependency, but pinning it avoids version surprises.
> - `playwright` — drives Chrome via CDP. **After `pip install`, run
>   `playwright install chromium` once** (downloads its own browser binaries —
>   even if you use system Chrome, Playwright needs them).

---

## 📝 License

MIT — do whatever you want, no warranty. See `LICENSE` if present, otherwise
treat this as MIT.

---

<div align="center">

**Made with 🍍 and too much caffeine.**

</div>
