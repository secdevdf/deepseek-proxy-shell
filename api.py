"""
DSP API — DeepSeekProxy como API HTTP, em arquivo único.

Modelo: UM único usuário. O que identifica a conversa é apenas o
`chat_id` (UUID do DeepSeek, ex: 2b2bc54a-40bf-481d-85b3-63624043c70b).

Estado:
    chats[chat_id] = {chat_id, url, titulo, criado_em, ultimo_uso}
    ativo          = último chat_id usado (usado quando não se passa session)

Endpoints:
    POST /send    {"prompt": "...", "session": "<uuid|url|null>", "new": false}
                  - session null      -> usa o chat "ativo" (se houver) ou
                                         a aba atual do Chrome
                  - session uuid/url  -> navega pra essa conversa e envia
                  - new=true          -> vai pra URL_HOME, envia e salva o novo
                  Retorna: {"chat_id","url","titulo","resposta","resposta_plana"}

    POST /open    {"session": "<uuid|url>"}
                  - navega a aba atual pra essa conversa
                  - marca como "ativo"
                  Retorna: {"chat_id","url","titulo"}

    POST /reset   {"session": "<uuid|url>"}
                  - remove do índice (não apaga no DeepSeek)

    GET  /chats   lista índice (mais recente primeiro) + "ativo"
    GET  /health  status (started, cdp_ok, logado, page_url, ativo, chats)
    GET  /resolve?session=...   diagnóstico

Dados:
    _dsp_data/chats.json
    _dsp_data/chrome_profile/
    _dsp_data/_temp/
"""
import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from playwright.async_api import async_playwright

# ============================== CONFIG ==============================

CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CDP_PORT = 9222
CDP_URL = f"http://127.0.0.1:{CDP_PORT}"
URL_HOME = "https://chat.deepseek.com/"

ANSWER_SEL = ".ds-assistant-message-main-content"
ANSWER_FALLBACKS = [
    ".ds-assistant-message-main-content",
    "[class*='assistant-message']",
]
STOP_SELECTORS = [
    "[class*='stop']",
    "button[aria-label*='stop' i]",
    "button[aria-label*='parar' i]",
]

_HERE = Path(__file__).resolve().parent
DATA_DIR = _HERE / "_dsp_data"
PROFILE_DIR = DATA_DIR / "chrome_profile"
INDEX_FILE = DATA_DIR / "chats.json"
TMP_DIR = DATA_DIR / "_temp"

try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
except OSError as e:
    raise SystemExit(
        f"Não consegui criar pasta de dados em {DATA_DIR}: {e}\n"
        f"Verifique permissões ou rode como administrador."
    )

os.environ["TEMP"] = str(TMP_DIR)
os.environ["TMP"] = str(TMP_DIR)
tempfile.tempdir = str(TMP_DIR)

POLL_MS = 500
RESP_TIMEOUT = 180.0
STABILITY_SECS = 3.0
CDP_WAIT_SECS = 40
NAV_WAIT_SECS = 20

# ============================== EXTRACT_JS ==============================

EXTRACT_JS = r"""
(root) => {
    const BUTTON_TEXTS = new Set([
        'copiar','copy','baixar','download','run','executar',
        'edit','editar','save','salvar','share','compartilhar',
        'regenerate','regenerar','like','dislike','thumbs up','thumbs down'
    ]);
    const UI_CLASS_HINTS = [
        'copy','download','toolbar','action','button','icon',
        'ds-icon','ds-button','code-block-header','code-header',
        'md-code-block-header','code-block-toolbar'
    ];
    function isUIShallow(el) {
        if (!el || el.nodeType !== 1) return false;
        const tag = el.tagName.toLowerCase();
        if (tag === 'button' || tag === 'svg' || tag === 'path' || tag === 'i') return true;
        const role = (el.getAttribute('role') || '').toLowerCase();
        if (role === 'button' || role === 'toolbar' || role === 'menuitem') return true;
        const cls = (el.getAttribute('class') || '').toLowerCase();
        for (const h of UI_CLASS_HINTS) if (cls.includes(h)) return true;
        return false;
    }
    function isCopyOnly(el) {
        if (!el || el.nodeType !== 1) return false;
        const t = (el.textContent || '').trim().toLowerCase();
        return BUTTON_TEXTS.has(t);
    }
    function detectLanguage(preEl, codeEl) {
        const cs = [codeEl, preEl, preEl && preEl.parentElement];
        for (const el of cs) {
            if (!el || el.nodeType !== 1) continue;
            const cls = (el.getAttribute('class') || '');
            let m = cls.match(/language-([a-z0-9+#_-]+)/i); if (m) return m[1].toLowerCase();
            m = cls.match(/lang(?:uage)?-([a-z0-9+#_-]+)/i); if (m) return m[1].toLowerCase();
            const dl = el.getAttribute('data-language') || el.getAttribute('data-lang');
            if (dl) return dl.toLowerCase();
        }
        let node = preEl;
        for (let i = 0; i < 3 && node; i++) {
            node = node.parentElement; if (!node) break;
            const hdr = node.querySelector('.code-block-header, .md-code-block-header, [class*="code-header"]');
            if (hdr) {
                const t = (hdr.textContent || '').trim().toLowerCase();
                const m = t.match(/\b(python|bash|sh|shell|powershell|pwsh|cmd|javascript|js|typescript|ts|json|html|css|sql|yaml|yml|xml|java|c|cpp|csharp|go|rust|ruby|php)\b/);
                if (m) return m[1];
            }
        }
        return '';
    }
    function convert(node) {
        if (!node) return '';
        if (node.nodeType === 3) return node.nodeValue || '';
        if (node.nodeType !== 1) return '';
        const tag = node.tagName.toLowerCase();
        if (isUIShallow(node)) return '';
        if (isCopyOnly(node)) return '';
        if (tag === 'pre') {
            const codeEl = node.querySelector('code') || node;
            const lang = detectLanguage(node, codeEl);
            let code = codeEl.textContent || '';
            code = code.replace(/^\n+/, '').replace(/\n+$/, '');
            return `\n\`\`\`${lang}\n${code}\n\`\`\`\n`;
        }
        if (tag === 'code') {
            const txt = node.textContent || '';
            if (!txt) return '';
            if (txt.includes('\n')) return `\n\`\`\`\n${txt}\n\`\`\`\n`;
            return '`' + txt + '`';
        }
        if (/^h[1-6]$/.test(tag)) {
            const lvl = parseInt(tag[1], 10);
            const inner = childrenToText(node).trim();
            if (!inner) return '';
            return '\n' + '#'.repeat(lvl) + ' ' + inner + '\n';
        }
        if (tag === 'hr') return '\n---\n';
        if (tag === 'br') return '\n';
        if (tag === 'blockquote') {
            const inner = childrenToText(node).trim();
            if (!inner) return '';
            return '\n' + inner.split('\n').map(l => '> ' + l).join('\n') + '\n';
        }
        if (tag === 'ul' || tag === 'ol') {
            const items = []; let idx = 1;
            for (const ch of node.children) {
                const ct = ch.tagName.toLowerCase();
                if (ct === 'li') {
                    const inner = childrenToText(ch).trim().replace(/\n+/g, ' ');
                    if (inner) { items.push((tag === 'ol' ? `${idx}. ` : '- ') + inner); idx++; }
                } else {
                    const t = childrenToText(ch).trim(); if (t) items.push(t);
                }
            }
            return '\n' + items.join('\n') + '\n';
        }
        if (tag === 'p') {
            const inner = childrenToText(node).trim();
            if (!inner) return '';
            return '\n' + inner + '\n';
        }
        if (tag === 'table') {
            const rows = [];
            for (const tr of node.querySelectorAll('tr')) {
                const cells = [];
                for (const c of tr.querySelectorAll('th, td'))
                    cells.push(childrenToText(c).trim().replace(/\n+/g, ' '));
                if (cells.length) rows.push('| ' + cells.join(' | ') + ' |');
            }
            if (rows.length >= 2) {
                const sep = '| ' + rows[0].split('|').slice(1,-1).map(() => '---').join(' | ') + ' |';
                return '\n' + rows[0] + '\n' + sep + '\n' + rows.slice(1).join('\n') + '\n';
            }
            return '\n' + rows.join('\n') + '\n';
        }
        return childrenToText(node);
    }
    function childrenToText(node) {
        let out = '';
        for (const ch of node.childNodes) out += convert(ch);
        return out;
    }
    if (!root) return '';
    const clone = root.cloneNode(true);
    const sels = [
        'button','[role="button"]','[role="toolbar"]','svg','.ds-icon',
        '[class*="copy"]','[class*="download"]','[class*="toolbar"]','[class*="action"]',
        '.code-block-header','.md-code-block-header','[class*="code-header"]'
    ];
    for (const s of sels) {
        try {
            clone.querySelectorAll(s).forEach(el => {
                if (el.querySelector && el.querySelector('pre, code')) return;
                el.remove();
            });
        } catch (e) {}
    }
    let md = childrenToText(clone);
    md = md.replace(/\r\n/g, '\n').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n');
    return md.trim();
}
"""

# ============================== LIMPEZA MARKDOWN ==============================

_UI_WORDS = {"copiar","copy","baixar","download","run","executar",
             "edit","editar","save","salvar","share","compartilhar",
             "regenerate","regenerar"}
_RE_ISOLATED_NUM = re.compile(r"^\s*-?\d{1,3}\s*$")
_RE_LEADING_NUM = re.compile(r"^\s*-?\d{1,3}\s+(?=[A-Za-zÀ-ÿ])")


def limpar_md(md: str) -> str:
    if not md:
        return ""
    out, in_code = [], False
    for line in md.split("\n"):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            out.append(line); continue
        if in_code:
            out.append(line); continue
        if s.lower() in _UI_WORDS:
            continue
        if _RE_ISOLATED_NUM.match(s):
            continue
        m = _RE_LEADING_NUM.match(line)
        if m and s.startswith("-") and len(s) <= 4:
            out.append(line[m.end():]); continue
        out.append(line)
    final, blanks = [], 0
    for l in out:
        if not l.strip():
            blanks += 1
            if blanks <= 1: final.append("")
        else:
            blanks = 0; final.append(l)
    return "\n".join(final).strip()

# ============================== CHROME ==============================

def cdp_up() -> bool:
    try:
        with urllib.request.urlopen(CDP_URL + "/json/version", timeout=2):
            return True
    except Exception:
        return False


def chrome_processando() -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq chrome.exe"],
            capture_output=True, text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).stdout.lower()
        return "chrome.exe" in out
    except Exception:
        return False


def launch_chrome() -> subprocess.Popen | None:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    if not Path(CHROME_EXE).is_file():
        print(f"[ERRO] Chrome não encontrado: {CHROME_EXE}")
        return None
    args = [
        CHROME_EXE,
        f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    try:
        p = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        print(f"[ROBO] Chrome iniciado. PID={p.pid}")
        return p
    except Exception as e:
        print(f"[ERRO] Falha ao lançar Chrome: {e}")
        return None


async def wait_cdp(timeout: float) -> bool:
    ini = time.monotonic()
    while time.monotonic() - ini < timeout:
        if cdp_up():
            return True
        await asyncio.sleep(1)
    return False


def manual_cmd_msg() -> str:
    return (
        f"Chrome não abriu CDP na porta {CDP_PORT}.\n"
        f"1) Feche TODOS os Chromes:  taskkill /IM chrome.exe /F\n"
        f"2) Abra manualmente:\n"
        f'   "{CHROME_EXE}" --remote-debugging-port={CDP_PORT} '
        f'--user-data-dir="{PROFILE_DIR}" --no-first-run --no-default-browser-check\n'
        f"3) Faça login no DeepSeek na janela aberta.\n"
        f"4) Chame /send ou /health novamente (a API reconecta sozinha)."
    )

# ============================== ÍNDICE ==============================

class Indice:
    """
    Estrutura em memória + disco:
        { "chats": { chat_id: {...} }, "ativo": chat_id | None }
    """

    def __init__(self):
        self.chats: dict[str, dict] = {}
        self.ativo: str | None = None
        self._carregar()

    def _carregar(self):
        if not INDEX_FILE.exists():
            return
        try:
            d = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
            # Compatibilidade: se veio no formato antigo (dict de id->entry),
            # extrai apenas os chats (ignorando chaves "ativo"/"chats").
            if isinstance(d, dict) and "chats" in d and isinstance(d["chats"], dict):
                self.chats = d["chats"]
                self.ativo = d.get("ativo")
            elif isinstance(d, dict):
                # formato antigo: id -> entry; usa chat_id como nova chave
                novos = {}
                for _, e in d.items():
                    cid = e.get("chat_id") or e.get("id")
                    if cid:
                        novos[cid] = {
                            "chat_id": cid,
                            "url": e.get("url"),
                            "titulo": e.get("titulo") or "(sem título)",
                            "criado_em": e.get("criado_em"),
                            "ultimo_uso": e.get("ultimo_uso"),
                        }
                self.chats = novos
                self.ativo = None
        except Exception as e:
            print(f"[AVISO] chats.json inválido: {e}. Começando vazio.")
            self.chats = {}
            self.ativo = None

    def _salvar(self):
        try:
            INDEX_FILE.write_text(
                json.dumps(
                    {"chats": self.chats, "ativo": self.ativo},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as e:
            print(f"[AVISO] falha ao salvar chats.json: {e}")

    def upsert(self, chat_id: str, url: str, titulo: str) -> dict:
        if not chat_id:
            raise ValueError("chat_id vazio")
        agora = time.strftime("%Y-%m-%dT%H:%M:%S")
        old = self.chats.get(chat_id, {})
        entry = {
            "chat_id": chat_id,
            "url": url,
            "titulo": titulo or old.get("titulo") or "(sem título)",
            "criado_em": old.get("criado_em") or agora,
            "ultimo_uso": agora,
        }
        self.chats[chat_id] = entry
        self.ativo = chat_id
        self._salvar()
        return entry

    def set_ativo(self, chat_id: str | None):
        self.ativo = chat_id
        self._salvar()

    def delete(self, chat_id: str) -> bool:
        if chat_id in self.chats:
            del self.chats[chat_id]
            if self.ativo == chat_id:
                self.ativo = None
            self._salvar()
            return True
        return False


estado = Indice()

# ============================== RESOLUÇÃO DE SESSION ==============================

_RE_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_RE_URL_CHAT = re.compile(r"/a/chat/s/([0-9a-fA-F-]{8,})")


def resolver_session(valor: str | None) -> str | None:
    """
    Devolve o chat_id (UUID) a partir do que veio em `session`:
      - None/vazio  -> None (significa "usa o ativo / aba atual")
      - URL         -> extrai o UUID
      - UUID        -> devolve
      - outra coisa -> erro 400 (não aceitamos mais ids lógicos)
    """
    if valor is None:
        return None
    v = str(valor).strip()
    if not v:
        return None
    if v.startswith("http://") or v.startswith("https://"):
        m = _RE_URL_CHAT.search(v)
        if not m:
            raise HTTPException(400, detail=f"URL sem chat_id reconhecível: {v}")
        return m.group(1)
    if _RE_UUID.match(v):
        return v
    raise HTTPException(
        400,
        detail="session deve ser um UUID ou URL do DeepSeek "
               "(ex: 2b2bc54a-40bf-481d-85b3-63624043c70b). "
               "Não aceitamos mais ids lógicos.",
    )

# ============================== SESSÃO PLAYWRIGHT ==============================

class Sessao:
    def __init__(self):
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None
        self.lock = asyncio.Lock()


sessao = Sessao()


async def garantir_sessao():
    if sessao.page and cdp_up():
        try:
            await sessao.page.evaluate("1")
            return
        except Exception:
            sessao.page = None

    if not cdp_up():
        if chrome_processando():
            raise HTTPException(
                503,
                detail="Chrome está aberto SEM CDP. Feche todos "
                       "(taskkill /IM chrome.exe /F) e chame /send de novo.",
            )
        launch_chrome()
        if not await wait_cdp(CDP_WAIT_SECS):
            raise HTTPException(503, detail=manual_cmd_msg())

    sessao.pw = await async_playwright().start()
    sessao.browser = await sessao.pw.chromium.connect_over_cdp(CDP_URL)
    if not sessao.browser.contexts:
        raise HTTPException(503, detail="Chrome conectado mas sem contexto.")
    sessao.context = sessao.browser.contexts[0]
    sessao.page = sessao.context.pages[0] if sessao.context.pages \
                  else await sessao.context.new_page()
    if "chat.deepseek.com" not in sessao.page.url:
        await sessao.page.goto(URL_HOME, wait_until="domcontentloaded")
        await sessao.page.wait_for_timeout(800)
    print(f"[ROBO] Sessão conectada. URL atual: {sessao.page.url}")


async def fechar_sessao():
    try:
        if sessao.browser: await sessao.browser.close()
    except Exception: pass
    try:
        if sessao.pw: await sessao.pw.stop()
    except Exception: pass
    sessao.page = sessao.context = sessao.browser = sessao.pw = None

# ============================== HELPERS DE DOM ==============================

async def _tem_textarea() -> bool:
    if not sessao.page:
        return False
    for sel in ("textarea", '[contenteditable="true"]'):
        try:
            if await sessao.page.locator(sel).count() > 0:
                return True
        except Exception:
            pass
    return False


async def _loc_textarea():
    if await sessao.page.locator("textarea").count() > 0:
        return sessao.page.locator("textarea").last
    if await sessao.page.locator('[contenteditable="true"]').count() > 0:
        return sessao.page.locator('[contenteditable="true"]').last
    raise HTTPException(
        401,
        detail="Caixa de mensagem não encontrada. Faça login no DeepSeek "
               "na janela do Chrome aberta pela API e tente de novo.",
    )


async def _capturar_chat_id_url_titulo() -> tuple[str | None, str, str]:
    url = sessao.page.url
    cid = None
    m = _RE_URL_CHAT.search(url)
    if m:
        cid = m.group(1)
    titulo = ""
    try:
        titulo = (await sessao.page.title()) or ""
    except Exception:
        pass
    if not titulo or titulo.lower() in ("deepseek", "chat", ""):
        try:
            titulo = await sessao.page.locator(
                '[class*="chat-title"], [class*="conversation-title"], '
                '[class*="session-title"]'
            ).first.inner_text(timeout=2000)
        except Exception:
            pass
    return cid, url, (titulo or "(sem título)").strip()


async def _navegar_para(url: str):
    try:
        await sessao.page.goto(url, wait_until="domcontentloaded")
    except Exception as e:
        raise HTTPException(502, detail=f"Falha ao navegar para {url}: {e}")
    try:
        await sessao.page.wait_for_selector(
            "textarea, [contenteditable='true']",
            timeout=int(NAV_WAIT_SECS * 1000),
        )
    except Exception:
        await sessao.page.wait_for_timeout(1500)


async def _seletor_resposta() -> str:
    for sel in ANSWER_FALLBACKS:
        try:
            if await sessao.page.locator(sel).count() > 0:
                return sel
        except Exception:
            pass
    return ANSWER_SEL


async def _enviar_e_aguardar(prompt: str, timeout: float, stability: float) -> tuple[str, str]:
    sel = await _seletor_resposta()
    respostas = sessao.page.locator(sel)
    qtd_ant = await respostas.count()
    txt_ant = ""
    if qtd_ant > 0:
        try:
            txt_ant = (await respostas.nth(qtd_ant - 1).inner_text()).strip()
        except Exception:
            pass

    ta = await _loc_textarea()
    await ta.fill(prompt)
    await ta.press("Enter")

    ini = time.monotonic()
    ult_mud = ini
    ult_txt = ""
    iniciou = False

    while time.monotonic() - ini < timeout:
        await sessao.page.wait_for_timeout(POLL_MS)
        try:
            qtd = await respostas.count()
        except Exception:
            continue
        if qtd == 0:
            continue
        try:
            txt = (await respostas.nth(qtd - 1).inner_text()).strip()
        except Exception:
            continue
        if not txt:
            continue

        if qtd > qtd_ant or txt != txt_ant:
            iniciou = True
        if txt != ult_txt:
            ult_txt = txt
            ult_mud = time.monotonic()

        gerando = False
        for s in STOP_SELECTORS:
            try:
                if await sessao.page.locator(s).count() > 0:
                    gerando = True
                    break
            except Exception:
                pass

        if iniciou and ult_txt and not gerando:
            if (time.monotonic() - ult_mud) >= stability:
                break

    if not ult_txt:
        raise HTTPException(504, detail="Timeout aguardando resposta do DeepSeek.")

    md = ""
    try:
        ultimo = respostas.nth(await respostas.count() - 1)
        md = await ultimo.evaluate(EXTRACT_JS)
    except Exception as e:
        print(f"[AVISO] Falha na extração markdown: {e}")
    md = limpar_md(md) or ult_txt
    return ult_txt, md

# ============================== MODELOS ==============================

class SendReq(BaseModel):
    prompt: str = Field(..., min_length=1)
    session: str | None = None          # UUID ou URL; None = ativo/aba atual
    new: bool = False                   # True = nova conversa
    timeout: float = Field(RESP_TIMEOUT, gt=0, le=600)
    stability: float = Field(STABILITY_SECS, gt=0, le=30)


class OpenReq(BaseModel):
    session: str = Field(..., min_length=5)   # UUID ou URL


class ResetReq(BaseModel):
    session: str = Field(..., min_length=5)   # UUID ou URL

# ============================== APP ==============================

@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"[ROBO] Dados em:  {DATA_DIR}")
    print(f"[ROBO] Perfil:    {PROFILE_DIR}")
    print(f"[ROBO] Índice:    {INDEX_FILE}")
    print(f"[ROBO] Chats no índice: {len(estado.chats)}")
    try:
        await garantir_sessao()
    except HTTPException as e:
        print(f"[ERRO] Startup: {e.detail}")
    except Exception as e:
        print(f"[ERRO] Startup: {type(e).__name__}: {e}")
    yield
    await fechar_sessao()


app = FastAPI(title="DSP API", lifespan=lifespan)


# Middleware: garante charset=utf-8 em respostas JSON
@app.middleware("http")
async def _force_utf8(request, call_next):
    response = await call_next(request)
    ct = response.headers.get("content-type", "")
    if ct.startswith("application/json") and "charset" not in ct.lower():
        response.headers["content-type"] = ct + "; charset=utf-8"
    return response


# ============================== ROTAS ==============================

@app.get("/health")
async def health():
    return {
        "started": sessao.page is not None,
        "cdp_ok": cdp_up(),
        "page_url": sessao.page.url if sessao.page else None,
        "logado": await _tem_textarea() if sessao.page else False,
        "ativo": estado.ativo,
        "chats": len(estado.chats),
    }


@app.get("/chats")
async def list_chats():
    items = list(estado.chats.values())
    items.sort(key=lambda c: c.get("ultimo_uso") or "", reverse=True)
    for c in items:
        c["ativo"] = (c.get("chat_id") == estado.ativo)
    return {"chats": items, "ativo": estado.ativo}


@app.get("/resolve")
async def resolve(session: str):
    try:
        cid = resolver_session(session)
    except HTTPException as e:
        raise e
    entry = estado.chats.get(cid) if cid else None
    return {
        "session_recebido": session,
        "chat_id_resolvido": cid,
        "encontrado_no_indice": entry is not None,
        "entry": entry,
    }


@app.post("/reset")
async def reset(req: ResetReq):
    cid = resolver_session(req.session)
    if not cid:
        raise HTTPException(400, detail="session obrigatório.")
    if not estado.delete(cid):
        raise HTTPException(404, detail=f"chat_id '{cid}' não encontrado no índice.")
    return {"ok": True, "chat_id": cid}


@app.post("/open")
async def open_chat(req: OpenReq):
    cid = resolver_session(req.session)
    assert cid is not None
    await garantir_sessao()
    async with sessao.lock:
        url = f"https://chat.deepseek.com/a/chat/s/{cid}"
        await _navegar_para(url)
        cid_real, url_real, titulo = await _capturar_chat_id_url_titulo()
        cid_final = cid_real or cid
        info = estado.upsert(cid_final, url_real, titulo)
        return {
            "chat_id": info["chat_id"],
            "url": info["url"],
            "titulo": info["titulo"],
        }


@app.post("/send")
async def send(req: SendReq):
    """
    Semântica:
      - `new=true`          -> vai pra URL_HOME, envia, salva o novo chat_id
      - `session=UUID/URL`  -> navega pra essa conversa, envia
      - `session=null`      -> usa o chat "ativo" (se houver); senão usa a aba
    """
    cid = resolver_session(req.session)
    await garantir_sessao()

    async with sessao.lock:
        if not await _tem_textarea():
            raise HTTPException(
                401,
                detail="Não logado ou caixa de mensagem não encontrada. "
                       "Faça login no DeepSeek na janela do Chrome aberta pela API.",
            )

        # Decide a navegação inicial
        if req.new:
            await _navegar_para(URL_HOME)
        elif cid:
            url_destino = f"https://chat.deepseek.com/a/chat/s/{cid}"
            if sessao.page.url != url_destino:
                await _navegar_para(url_destino)
        elif estado.ativo:
            url_destino = estado.chats.get(estado.ativo, {}).get("url") \
                          or f"https://chat.deepseek.com/a/chat/s/{estado.ativo}"
            if sessao.page.url != url_destino:
                await _navegar_para(url_destino)
        # else: sem session, sem ativo, sem new -> usa a aba atual (comportamento CLI)

        # Envia e aguarda
        try:
            plano, md = await _enviar_e_aguardar(req.prompt, req.timeout, req.stability)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(500, detail=f"{type(e).__name__}: {e}")

        # Se a URL ainda é a home (acontece em new=true), espera o redirect
        if sessao.page.url.rstrip("/") == URL_HOME.rstrip("/"):
            for _ in range(20):  # até ~4s
                await sessao.page.wait_for_timeout(200)
                if sessao.page.url.rstrip("/") != URL_HOME.rstrip("/"):
                    break

        await sessao.page.wait_for_timeout(300)
        cid_real, url_real, titulo = await _capturar_chat_id_url_titulo()
        cid_final = cid_real or cid
        if not cid_final:
            raise HTTPException(
                500,
                detail="Não consegui identificar o chat_id da conversa após o envio.",
            )
        info = estado.upsert(cid_final, url_real, titulo)

        return {
            "chat_id": info["chat_id"],
            "url": info["url"],
            "titulo": info["titulo"],
            "resposta": md,
            "resposta_plana": plano,
        }
