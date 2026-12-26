#!/usr/bin/env python3
"""
ia.py — cliente CLI + modo interativo para a DSP API (DeepSeekProxy).

Dois modos de uso:

1) MODO ONE-SHOT (com argumentos):
    python ia.py --prompt "olá"
    python ia.py --prompt "olá" --session <uuid|url>
    python ia.py --prompt "olá" --new
    python ia.py --chats
    python ia.py --health
    python ia.py --open <uuid|url>
    python ia.py --resolve <uuid|url>
    python ia.py --reset <uuid|url>

2) MODO INTERATIVO (sem argumentos, ou -i/--interactive):
    python ia.py
    python ia.py -i
    python ia.py -i --session <uuid|url>

    Dentro do loop, digite prompts normalmente. Comandos especiais
    começam com "/" (veja /help):

      /chats                  lista conversas (marca ativo com *)
      /open <uuid|url>        abre e marca como ativo
      /use <uuid|url>         atalho pra /open
      /session <uuid|url>     só troca a sessão (navega)
      /new                    próxima mensagem será em nova conversa
      /new <prompt>           nova conversa + envia prompt
      /reset <uuid|url>       remove do índice
      /health                 status da API
      /where                  mostra chat ativo (índice + URL atual)
      /save-code <arq> [n]    salva o n-ésimo bloco de código da última resposta
      /banner                 mostra o banner figlet "DEEPSHELL"
      /help                   esta ajuda
      /sair | sair            encerra

    Interpolação no prompt:
      $(cat arquivo)          injeta o conteúdo cru do arquivo (sem banner)
      $(ls)                   injeta a listagem
      $(head arquivo 20)      injeta as 20 primeiras linhas (numeradas)
      $(tail arquivo 20)      injeta as 20 últimas linhas (numeradas)
      `cat arquivo`           sintaxe alternativa (backtick)
      resuma < arquivo        pipe: lê o arquivo e anexa como contexto

    Auto-save de código:
      "... salva em arquivo.py"   extrai o último bloco de código e salva
      "... save as arquivo.py"    idem (em inglês)

Variáveis de ambiente:
    DSP_API           URL base da API (default: http://localhost:8000)
    DSP_NO_COLOR=1    desliga cores ANSI
    DSP_NO_BANNER=1   desliga o banner automático (o /banner continua funcionando)
"""
import argparse
import contextlib as _ctx_interp
import datetime
import io as _io_interp
import json
import os
import pathlib
import platform
import re
import re as _re_interp
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = os.environ.get("DSP_API", "http://localhost:8000").rstrip("/")
NO_COLOR = bool(os.environ.get("DSP_NO_COLOR")) or not sys.stdout.isatty()
NO_BANNER = bool(os.environ.get("DSP_NO_BANNER"))

# ============================== CORES ANSI ==============================

class C:
    RESET = "\033[0m" if not NO_COLOR else ""
    BOLD = "\033[1m" if not NO_COLOR else ""
    DIM = "\033[2m" if not NO_COLOR else ""
    ITALIC = "\033[3m" if not NO_COLOR else ""
    UNDERLINE = "\033[4m" if not NO_COLOR else ""

    RED = "\033[31m" if not NO_COLOR else ""
    GREEN = "\033[32m" if not NO_COLOR else ""
    YELLOW = "\033[33m" if not NO_COLOR else ""
    BLUE = "\033[34m" if not NO_COLOR else ""
    MAGENTA = "\033[35m" if not NO_COLOR else ""
    CYAN = "\033[36m" if not NO_COLOR else ""

    BRIGHT_BLACK = "\033[90m" if not NO_COLOR else ""
    BRIGHT_RED = "\033[91m" if not NO_COLOR else ""
    BRIGHT_GREEN = "\033[92m" if not NO_COLOR else ""
    BRIGHT_YELLOW = "\033[93m" if not NO_COLOR else ""
    BRIGHT_BLUE = "\033[94m" if not NO_COLOR else ""
    BRIGHT_MAGENTA = "\033[95m" if not NO_COLOR else ""
    BRIGHT_CYAN = "\033[96m" if not NO_COLOR else ""
    BRIGHT_WHITE = "\033[97m" if not NO_COLOR else ""


# ============================== BANNER ==============================

# Gradiente vertical (topo -> base) aplicado linha por linha do figlet.
_GRADIENTE_BANNER = [
    "\033[38;5;39m",   # azul claro
    "\033[38;5;45m",   # ciano
    "\033[38;5;51m",   # ciano claro
    "\033[38;5;49m",   # verde-água
    "\033[38;5;48m",   # verde
    "\033[38;5;47m",   # verde claro
    "\033[38;5;46m",   # verde vivo
]

# Banner de fallback (usado quando pyfiglet não está instalado)
_BANNER_FALLBACK = r"""
  ____  _____ _____ ____  ____  _   _ _____ _     _
 |  _ \| ____| ____|  _ \/ ___|| | | | ____| |   | |
 | | | |  _| |  _| | |_) \___ \| |_| |  _| | |   | |
 | |_| | |___| |___|  __/ ___) |  _  | |___| |___| |
 |____/|_____|_____|_|   |____/|_| |_|_____|_____|_|
"""


def _banner_figlet() -> str:
    """
    Devolve o banner "DEEPSHELL" em figlet (se pyfiglet instalado)
    ou um fallback ASCII simples.
    """
    texto = "DEEPSHELL"
    try:
        from pyfiglet import figlet_format
        # 'slant' é bonito, moderno e não é largo demais
        return figlet_format(texto, font="slant")
    except ImportError:
        return _BANNER_FALLBACK.strip("\n")
    except Exception:
        return _BANNER_FALLBACK.strip("\n")


def _aplicar_gradiente(texto: str) -> str:
    """Aplica gradiente vertical linha por linha, respeitando NO_COLOR."""
    if NO_COLOR:
        return texto
    linhas = texto.split("\n")
    saida = []
    for i, linha in enumerate(linhas):
        cor = _GRADIENTE_BANNER[i % len(_GRADIENTE_BANNER)]
        saida.append(f"{cor}{linha}{C.RESET}")
    return "\n".join(saida)


def mostrar_banner():
    """Imprime o banner do DEEPSHELL (figlet + tagline)."""
    bruto = _banner_figlet()
    colorido = _aplicar_gradiente(bruto)
    print()
    print(colorido)
    print(f"  {C.DIM}DeepSeek · HTTP API + REPL · v1.0{C.RESET}")
    print(f"  {C.DIM}Type {C.RESET}{C.BRIGHT_CYAN}/help{C.RESET}{C.DIM} for commands, "
          f"{C.RESET}{C.BRIGHT_CYAN}/sair{C.RESET}{C.DIM} to quit{C.RESET}")
    print()


# ============================== HTTP ==============================

def _http(method: str, path: str, body: dict | None = None, timeout: float = 240.0) -> dict:
    url = API_BASE + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("latin-1")
            return json.loads(text) if text else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", errors="replace")
        try:
            err = json.loads(text)
            detail = err.get("detail", text)
        except Exception:
            detail = text
        raise RuntimeError(f"HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Não consegui falar com {url}: {e.reason}\n"
            f"[DICA] A API está rodando? Tente:  irm {API_BASE}/health"
        )


def api_send(prompt: str, session: str | None = None, new: bool = False) -> dict:
    body: dict = {"prompt": prompt, "new": new}
    if session is not None:
        body["session"] = session
    return _http("POST", "/send", body)


def api_open(session: str) -> dict:
    return _http("POST", "/open", {"session": session})


def api_reset(session: str) -> dict:
    return _http("POST", "/reset", {"session": session})


def api_chats() -> dict:
    return _http("GET", "/chats")


def api_health() -> dict:
    return _http("GET", "/health", timeout=10.0)


def api_resolve(session: str) -> dict:
    q = urllib.parse.urlencode({"session": session})
    return _http("GET", f"/resolve?{q}", timeout=10.0)


def limpar_tela():
    if platform.system() == "Windows":
        os.system("cls")
    else:
        os.system("clear")


# ============================== VALIDAÇÃO DE SESSION ==============================

_RE_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_RE_URL_CHAT = re.compile(r"/a/chat/s/([0-9a-fA-F-]{8,})")


def validar_session(valor: str | None) -> str | None:
    """
    Aceita UUID ou URL. Se URL, devolve como está (a API extrai o UUID).
    Se UUID, devolve como está.
    """
    if valor is None:
        return None
    v = str(valor).strip()
    if not v:
        return None
    if v.startswith("http://") or v.startswith("https://"):
        if not _RE_URL_CHAT.search(v):
            raise ValueError(f"URL sem chat_id reconhecível: {v}")
        return v
    if _RE_UUID.match(v):
        return v
    raise ValueError(
        f"--session deve ser UUID ou URL do DeepSeek "
        f"(ex: 2b2bc54a-40bf-481d-85b3-63624043c70b). Veio: {v}"
    )


# ============================== SAÍDAS ==============================

def imprimir_chats():
    data = api_chats()
    chats = data.get("chats", [])
    if not chats:
        print(f"{C.DIM}(nenhum chat salvo ainda){C.RESET}")
        return
    print(f"{C.BOLD}{'':1} {'CHAT_ID':<38} TÍTULO{C.RESET}")
    print(f"{C.BRIGHT_BLACK}" + "-" * 90 + f"{C.RESET}")
    for c in chats:
        marcador = f"{C.BRIGHT_GREEN}*{C.RESET}" if c.get("ativo") else " "
        print(f"{marcador} {C.CYAN}{c.get('chat_id',''):<38}{C.RESET} "
              f"{c.get('titulo','')}")
        print(f"    {C.DIM}url:{C.RESET} {c.get('url','')}")
        print(f"    {C.DIM}último uso:{C.RESET} {c.get('ultimo_uso','')}")


def imprimir_health():
    h = api_health()
    print(json.dumps(h, indent=2, ensure_ascii=False))
    if not h.get("started"):
        print(f"\n{C.YELLOW}[ALERTA]{C.RESET} Sessão não iniciada. Verifique se o Chrome abriu com CDP.")
        print(f"        Feche todos os Chromes:  {C.BOLD}taskkill /IM chrome.exe /F{C.RESET}")
        print(f"        E chame o comando de novo.")


def imprimir_resposta(r: dict):
    """Imprime a resposta formatada (modo one-shot)."""
    titulo = r.get("titulo") or "(sem título)"
    cid = r.get("chat_id") or "-"
    url = r.get("url") or ""
    resposta = r.get("resposta", "")

    largura = 60
    print()
    print(f"{C.BRIGHT_CYAN}{'═' * largura}{C.RESET}")
    print(f"  {C.BOLD}{C.BRIGHT_WHITE}{titulo}{C.RESET}")
    print(f"  {C.DIM}cid:{C.RESET} {C.CYAN}{cid}{C.RESET}")
    print(f"  {C.DIM}url:{C.RESET} {C.BRIGHT_BLACK}{url}{C.RESET}")
    print(f"{C.BRIGHT_CYAN}{'═' * largura}{C.RESET}")
    print()
    print(resposta)
    print()
    print(f"{C.BRIGHT_CYAN}{'═' * largura}{C.RESET}")


# ============================== STREAM / SPINNER ==============================

def _spinner(msg: str, stop_evt: threading.Event):
    """Imprime um spinner enquanto a requisição está em andamento."""
    if NO_COLOR:
        return
    frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    ini = time.monotonic()
    i = 0
    while not stop_evt.is_set():
        seg = time.monotonic() - ini
        frame = frames[i % len(frames)]
        sys.stdout.write(f"\r{C.BRIGHT_CYAN}{frame}{C.RESET} {C.DIM}{msg} ({seg:.1f}s){C.RESET}")
        sys.stdout.flush()
        i += 1
        time.sleep(0.1)
    sys.stdout.write("\r" + " " * (len(msg) + 30) + "\r")
    sys.stdout.flush()


def chamar_send_com_spinner(prompt: str, session: str | None = None, new: bool = False) -> dict:
    """
    Chama /send mostrando um spinner no terminal enquanto espera.
    """
    stop = threading.Event()
    th = threading.Thread(target=_spinner, args=("aguardando resposta do DeepSeek...", stop), daemon=True)
    th.start()
    try:
        return api_send(prompt, session=session, new=new)
    finally:
        stop.set()
        th.join(timeout=1)


# ============================== MODO INTERATIVO ==============================

def _prompt_usuario(session_atual: str | None, new_flag: bool) -> str:
    """Monta o prefixo do prompt do loop (com cwd + sessão)."""
    if new_flag:
        sess = f"{C.BRIGHT_YELLOW}nova conversa{C.RESET}"
    elif session_atual:
        curto = session_atual if len(session_atual) <= 12 else session_atual[:8] + "…"
        sess = f"{C.BRIGHT_CYAN}{curto}{C.RESET}"
    else:
        sess = f"{C.DIM}ativo{C.RESET}"
    cwd = pathlib.Path.cwd().name or "/"
    return (f"{C.BRIGHT_GREEN}{cwd}{C.RESET} {C.DIM}({sess}){C.RESET}"
            f"{C.BOLD}»{C.RESET} ")


def _ajuda():
    print(f"""
{C.BOLD}Comandos disponíveis:{C.RESET}

  {C.BRIGHT_CYAN}/chats{C.RESET}                  lista conversas (marca ativo com {C.BRIGHT_GREEN}*{C.RESET})
  {C.BRIGHT_CYAN}/open{C.RESET} <uuid|url>        abre a conversa e marca como ativa
  {C.BRIGHT_CYAN}/use{C.RESET} <uuid|url>         atalho pra /open
  {C.BRIGHT_CYAN}/session{C.RESET} <uuid|url>     só troca a sessão (navega)
  {C.BRIGHT_CYAN}/new{C.RESET}                    próxima mensagem será em nova conversa
  {C.BRIGHT_CYAN}/new{C.RESET} <prompt>           nova conversa + envia prompt
  {C.BRIGHT_CYAN}/reset{C.RESET} <uuid|url>       remove do índice (não apaga no DeepSeek)
  {C.BRIGHT_CYAN}/health{C.RESET}                 status da API
  {C.BRIGHT_CYAN}/where{C.RESET}                  mostra o chat ativo (índice + URL atual)

  {C.BRIGHT_CYAN}/ls{C.RESET} [caminho]           lista arquivos e pastas
  {C.BRIGHT_CYAN}/cat{C.RESET} <arquivo> [-n] [-m N]  mostra conteúdo do arquivo
  {C.BRIGHT_CYAN}/head{C.RESET} <arquivo> [N]     primeiras N linhas
  {C.BRIGHT_CYAN}/tail{C.RESET} <arquivo> [N]     últimas N linhas
  {C.BRIGHT_CYAN}/pwd{C.RESET}                    mostra diretório atual
  {C.BRIGHT_CYAN}/cd{C.RESET} [caminho]           muda diretório
  {C.BRIGHT_CYAN}/clear{C.RESET}                  limpa a tela
  {C.BRIGHT_CYAN}/banner{C.RESET}                 mostra o banner DEEPSHELL
  {C.BRIGHT_CYAN}/save-code{C.RESET} <arq> [n]    salva o n-ésimo bloco de código (default: último)

{C.BOLD}Interpolação no prompt:{C.RESET}

  {C.BRIGHT_CYAN}$(cat arquivo){C.RESET}          injeta o conteúdo cru do arquivo (sem banner)
  {C.BRIGHT_CYAN}$(ls){C.RESET}                   injeta a listagem
  {C.BRIGHT_CYAN}$(head arq 20){C.RESET}          injeta as 20 primeiras linhas (numeradas)
  {C.BRIGHT_CYAN}$(tail arq 20){C.RESET}          injeta as 20 últimas linhas (numeradas)
  {C.BRIGHT_CYAN}`cat arquivo`{C.RESET}           sintaxe alternativa (backtick)
  {C.BRIGHT_CYAN}resuma < arquivo{C.RESET}        pipe: lê o arquivo e anexa como contexto

  Comandos permitidos dentro de $(...): {C.DIM}cat, ls, head, tail, pwd{C.RESET}
  {C.YELLOW}Comandos do SO (rm, curl, etc.) NÃO são executados — só os internos.{C.RESET}

{C.BOLD}Auto-save de código:{C.RESET}

  {C.BRIGHT_CYAN}... e salva em novo.py{C.RESET}   salva o último bloco de código da resposta
  {C.BRIGHT_CYAN}... save as novo.py{C.RESET}      idem (em inglês)
  {C.DIM}Também funciona com: salv[ae], escrev[ae], grav[ae], write{C.RESET}
  {C.DIM}Sobrescreve? Faz backup automático em {C.RESET}novo.py.bak{C.DIM} antes.{C.RESET}

  {C.BRIGHT_CYAN}/help{C.RESET}                   esta ajuda
  {C.BRIGHT_CYAN}/sair{C.RESET}                   encerra (também: sair, exit, quit)

{C.DIM}Dica:{C.RESET} qualquer texto que {C.BOLD}não{C.RESET} comece com "/" é enviado como prompt.
""".rstrip())


def _mostrar_where():
    try:
        h = api_health()
    except RuntimeError as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}")
        return
    ativo = h.get("ativo")
    url = h.get("page_url")
    titulo = "(sem título)"
    if ativo:
        try:
            for c in api_chats().get("chats", []):
                if c.get("chat_id") == ativo:
                    titulo = c.get("titulo", titulo)
                    break
        except RuntimeError:
            pass
    print(f"  {C.DIM}chat ativo (índice):{C.RESET} {C.BRIGHT_CYAN}{ativo or '(nenhum)'}{C.RESET}")
    print(f"  {C.DIM}título:{C.RESET}             {titulo}")
    print(f"  {C.DIM}URL atual no Chrome:{C.RESET} {url}")


def _resolver_chat_id_simples(valor: str) -> str | None:
    v = valor.strip()
    if not v:
        return None
    if v.startswith("http://") or v.startswith("https://"):
        m = _RE_URL_CHAT.search(v)
        return m.group(1) if m else None
    if _RE_UUID.match(v):
        return v
    return None


# ============================== MINI-SHELL (ls, cat, ...) ==============================

_SHELL_ATIVO = False


def _fmt_tamanho(n: int) -> str:
    """Formata bytes em unidade legível (B, KB, MB, GB)."""
    for unidade in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f}{unidade}" if unidade == "B" else f"{n:.1f}{unidade}"
        n /= 1024
    return f"{n:.1f}PB"


def _fmt_data(ts: float) -> str:
    """Formata timestamp em 'YYYY-MM-DD HH:MM'."""
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _ler_arquivo_cru(caminho_str: str, max_linhas: int = 0) -> str | None:
    """
    Lê um arquivo e devolve o conteúdo CRU (sem banners, sem cores).
    Usado pela interpolação $(...) pra não injetar lixo no prompt.
    Retorna None em caso de erro.
    """
    caminho = pathlib.Path(caminho_str)
    if not caminho.exists() or caminho.is_dir():
        return None

    try:
        tamanho = caminho.stat().st_size
    except OSError:
        return None

    if tamanho > 2 * 1024 * 1024:
        max_linhas = max_linhas or 1000

    try:
        with caminho.open("r", encoding="utf-8") as f:
            linhas = f.readlines()
    except UnicodeDecodeError:
        with caminho.open("r", encoding="latin-1") as f:
            linhas = f.readlines()
    except OSError:
        return None

    if max_linhas > 0:
        linhas = linhas[:max_linhas]
    return "".join(linhas).rstrip("\n")


def cmd_ls(arg: str = "") -> None:
    """
    Lista arquivos e pastas. Uso:
        ls              -> diretório atual
        ls <caminho>    -> diretório específico
        ls -a <caminho> -> inclui ocultos (começam com .)
    """
    mostrar_ocultos = False
    alvo = arg.strip()

    if alvo.startswith("-a"):
        mostrar_ocultos = True
        alvo = alvo[2:].strip()

    caminho = pathlib.Path(alvo) if alvo else pathlib.Path.cwd()

    if not caminho.exists():
        print(f"{C.RED}[ERRO]{C.RESET} caminho não existe: {caminho}")
        return

    if caminho.is_file():
        st = caminho.stat()
        print(f"  {C.BRIGHT_WHITE}{caminho.name}{C.RESET}")
        print(f"  {C.DIM}tamanho:{C.RESET} {_fmt_tamanho(st.st_size)}")
        print(f"  {C.DIM}modificado:{C.RESET} {_fmt_data(st.st_mtime)}")
        return

    try:
        itens = sorted(
            caminho.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
    except PermissionError:
        print(f"{C.RED}[ERRO]{C.RESET} sem permissão para ler: {caminho}")
        return

    if not mostrar_ocultos:
        itens = [p for p in itens if not p.name.startswith(".")]

    if not itens:
        print(f"{C.DIM}(vazio){C.RESET}")
        return

    print(f"{C.DIM}{caminho}{C.RESET}")
    print(f"{C.BRIGHT_BLACK}" + "-" * 70 + f"{C.RESET}")

    for p in itens:
        try:
            st = p.stat()
        except OSError:
            continue

        if p.is_dir():
            icone = f"{C.BRIGHT_BLUE}📁{C.RESET}"
            nome = f"{C.BOLD}{C.BRIGHT_BLUE}{p.name}/{C.RESET}"
            tam = f"{C.DIM}{'<DIR>':>10}{C.RESET}"
        elif p.is_symlink():
            icone = f"{C.BRIGHT_MAGENTA}🔗{C.RESET}"
            nome = f"{C.MAGENTA}{p.name}{C.RESET}"
            tam = f"{_fmt_tamanho(st.st_size):>10}"
        else:
            icone = f"{C.DIM}📄{C.RESET}"
            nome = f"{p.name}"
            tam = f"{C.BRIGHT_GREEN}{_fmt_tamanho(st.st_size):>10}{C.RESET}"

        data = f"{C.DIM}{_fmt_data(st.st_mtime)}{C.RESET}"
        print(f"  {icone}  {tam}  {data}  {nome}")

    dirs = sum(1 for p in itens if p.is_dir())
    arqs = len(itens) - dirs
    print(f"{C.BRIGHT_BLACK}" + "-" * 70 + f"{C.RESET}")
    print(f"{C.DIM}{dirs} pasta(s), {arqs} arquivo(s){C.RESET}")


def cmd_cat(arg: str, max_linhas: int = 0) -> None:
    """
    Mostra o conteúdo de um arquivo (COM banner bonito).
    Para uso em $(...) o conteúdo cru é usado (ver _ler_arquivo_cru).
    """
    if not arg.strip():
        print(f"{C.YELLOW}[AVISO]{C.RESET} uso: cat <arquivo> [-n] [-m N]")
        return

    partes = arg.split()
    caminho_str = partes[0]
    numerar = "-n" in partes
    limite = max_linhas

    if "-m" in partes:
        try:
            i = partes.index("-m")
            limite = int(partes[i + 1])
        except (IndexError, ValueError):
            print(f"{C.RED}[ERRO]{C.RESET} uso: cat <arquivo> -m <linhas>")
            return

    caminho = pathlib.Path(caminho_str)
    if not caminho.exists():
        print(f"{C.RED}[ERRO]{C.RESET} arquivo não existe: {caminho}")
        return
    if caminho.is_dir():
        print(f"{C.RED}[ERRO]{C.RESET} '{caminho}' é um diretório (use ls).")
        return

    try:
        tamanho = caminho.stat().st_size
    except OSError as e:
        print(f"{C.RED}[ERRO]{C.RESET} não consegui acessar: {e}")
        return

    if tamanho > 5 * 1024 * 1024 and limite == 0:
        print(f"{C.YELLOW}[AVISO]{C.RESET} arquivo grande ({_fmt_tamanho(tamanho)}). "
              f"Use {C.BRIGHT_CYAN}cat {caminho.name} -m 100{C.RESET} "
              f"para ver só o começo.")
        return

    try:
        with caminho.open("r", encoding="utf-8") as f:
            linhas = f.readlines()
    except UnicodeDecodeError:
        with caminho.open("r", encoding="latin-1") as f:
            linhas = f.readlines()
    except OSError as e:
        print(f"{C.RED}[ERRO]{C.RESET} falha ao ler: {e}")
        return

    if limite > 0:
        linhas = linhas[:limite]

    print(f"{C.BRIGHT_CYAN}┌── {caminho.name} ({_fmt_tamanho(tamanho)}) "
          f"{'─' * 40}{C.RESET}")
    for i, linha in enumerate(linhas, start=1):
        linha = linha.rstrip("\n\r")
        if numerar:
            print(f"{C.BRIGHT_BLACK}{i:>5}{C.RESET}  {linha}")
        else:
            print(linha)
    print(f"{C.BRIGHT_CYAN}└{'─' * 60}{C.RESET}")

    if limite > 0 and len(linhas) == limite:
        try:
            total = sum(1 for _ in caminho.open("r", encoding="utf-8", errors="ignore"))
        except Exception:
            total = "?"
        print(f"{C.DIM}... mostrando {limite} de {total} linhas "
              f"(use cat sem -m pra ver tudo){C.RESET}")


def cmd_pwd(arg: str = "") -> None:
    """Mostra o diretório atual."""
    print(f"{C.BRIGHT_CYAN}{pathlib.Path.cwd()}{C.RESET}")


def cmd_cd(arg: str = "") -> None:
    """
    Muda o diretório de trabalho do ia.py.
        cd             -> vai pra home
        cd <caminho>   -> muda pra pasta
        cd ..          -> sobe um nível
    """
    alvo = arg.strip()
    try:
        if not alvo:
            novo = pathlib.Path.home()
        else:
            novo = pathlib.Path(alvo).expanduser()
            if not novo.is_absolute():
                novo = pathlib.Path.cwd() / novo
            novo = novo.resolve()

        if not novo.exists():
            print(f"{C.RED}[ERRO]{C.RESET} diretório não existe: {novo}")
            return
        if not novo.is_dir():
            print(f"{C.RED}[ERRO]{C.RESET} não é diretório: {novo}")
            return

        os.chdir(novo)
        print(f"{C.DIM}{pathlib.Path.cwd()}{C.RESET}")
    except Exception as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}")


def cmd_head(arg: str = "") -> None:
    """Mostra as primeiras linhas de um arquivo. Uso: head <arquivo> [N]"""
    partes = arg.split()
    if not partes:
        print(f"{C.YELLOW}[AVISO]{C.RESET} uso: head <arquivo> [N] (default N=10)")
        return
    n = 10
    if len(partes) > 1:
        try:
            n = int(partes[1])
        except ValueError:
            print(f"{C.RED}[ERRO]{C.RESET} N deve ser número")
            return

    caminho = pathlib.Path(partes[0])
    if not caminho.exists():
        print(f"{C.RED}[ERRO]{C.RESET} arquivo não existe: {caminho}")
        return

    try:
        with caminho.open("r", encoding="utf-8") as f:
            linhas = f.readlines()[:n]
    except UnicodeDecodeError:
        with caminho.open("r", encoding="latin-1") as f:
            linhas = f.readlines()[:n]
    except OSError as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}")
        return

    for i, linha in enumerate(linhas, start=1):
        print(f"{C.BRIGHT_BLACK}{i:>5}{C.RESET}  {linha.rstrip()}")


def cmd_tail(arg: str = "") -> None:
    """Mostra as últimas linhas de um arquivo. Uso: tail <arquivo> [N]"""
    partes = arg.split()
    if not partes:
        print(f"{C.YELLOW}[AVISO]{C.RESET} uso: tail <arquivo> [N] (default N=10)")
        return
    n = 10
    if len(partes) > 1:
        try:
            n = int(partes[1])
        except ValueError:
            print(f"{C.RED}[ERRO]{C.RESET} N deve ser número")
            return

    caminho = pathlib.Path(partes[0])
    if not caminho.exists():
        print(f"{C.RED}[ERRO]{C.RESET} arquivo não existe: {caminho}")
        return
    try:
        with caminho.open("r", encoding="utf-8") as f:
            linhas = f.readlines()
    except UnicodeDecodeError:
        with caminho.open("r", encoding="latin-1") as f:
            linhas = f.readlines()
    except OSError as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}")
        return

    ultimas = linhas[-n:]
    base = len(linhas) - len(ultimas)
    for i, linha in enumerate(ultimas, start=base + 1):
        print(f"{C.BRIGHT_BLACK}{i:>5}{C.RESET}  {linha.rstrip()}")


# ============================== INTERPOLAÇÃO DE $(...) ==============================

_COMANDOS_INTERNOS = {
    "cat": cmd_cat,
    "ls": cmd_ls,
    "head": cmd_head,
    "tail": cmd_tail,
    "pwd": cmd_pwd,
}


def _capturar_saida(func, arg: str) -> str:
    buf = _io_interp.StringIO()
    try:
        with _ctx_interp.redirect_stdout(buf):
            func(arg)
    except Exception as e:
        return f"[ERRO ao executar comando interno: {e}]"
    return buf.getvalue().rstrip("\n")


def _executar_comando_interno(expressao: str) -> str:
    """
    Recebe o conteúdo de $(...), ex: "cat start.psh" ou "ls -a"
    e executa usando os comandos internos do ia.py.
    Devolve a saída como string (sem cores ANSI e SEM banners de cat/head/tail).
    """
    expressao = expressao.strip()
    if not expressao:
        return ""

    partes = expressao.split(maxsplit=1)
    cmd = partes[0].lower()
    arg = partes[1].strip() if len(partes) > 1 else ""

    if cmd not in _COMANDOS_INTERNOS:
        return (
            f"[ERRO] comando '{cmd}' não é permitido dentro de $(...). "
            f"Permitidos: {', '.join(sorted(_COMANDOS_INTERNOS))}"
        )

    # ---- CASO ESPECIAL: cat/head/tail -> ler cru, SEM banner ----
    if cmd == "cat":
        partes_arg = arg.split()
        if not partes_arg:
            return "[ERRO] uso: $(cat <arquivo>)"
        caminho_str = partes_arg[0]
        limite = 0
        if "-m" in partes_arg:
            try:
                i = partes_arg.index("-m")
                limite = int(partes_arg[i + 1])
            except (IndexError, ValueError):
                pass
        conteudo = _ler_arquivo_cru(caminho_str, max_linhas=limite)
        if conteudo is None:
            return f"[ERRO] não consegui ler: {caminho_str}"
        return conteudo

    if cmd == "head":
        partes_arg = arg.split()
        if not partes_arg:
            return "[ERRO] uso: $(head <arquivo> [N])"
        n = 10
        if len(partes_arg) > 1:
            try:
                n = int(partes_arg[1])
            except ValueError:
                pass
        conteudo = _ler_arquivo_cru(partes_arg[0], max_linhas=n)
        if conteudo is None:
            return f"[ERRO] não consegui ler: {partes_arg[0]}"
        return "\n".join(
            f"{i:>5}  {l.rstrip()}"
            for i, l in enumerate(conteudo.splitlines(), start=1)
        )

    if cmd == "tail":
        partes_arg = arg.split()
        if not partes_arg:
            return "[ERRO] uso: $(tail <arquivo> [N])"
        n = 10
        if len(partes_arg) > 1:
            try:
                n = int(partes_arg[1])
            except ValueError:
                pass
        caminho = pathlib.Path(partes_arg[0])
        if not caminho.exists() or caminho.is_dir():
            return f"[ERRO] não consegui ler: {partes_arg[0]}"
        try:
            with caminho.open("r", encoding="utf-8") as f:
                linhas = f.readlines()
        except UnicodeDecodeError:
            with caminho.open("r", encoding="latin-1") as f:
                linhas = f.readlines()
        except OSError:
            return f"[ERRO] não consegui ler: {partes_arg[0]}"
        ultimas = linhas[-n:]
        base = len(linhas) - len(ultimas)
        return "\n".join(
            f"{i:>5}  {l.rstrip()}"
            for i, l in enumerate(ultimas, start=base + 1)
        )

    # ---- Demais comandos (ls, pwd): captura normal, só strip de ANSI ----
    func = _COMANDOS_INTERNOS[cmd]
    saida = _capturar_saida(func, arg)
    saida = _re_interp.sub(r"\x1b\[[0-9;]*m", "", saida)
    return saida


def _interpretar_prompt(prompt: str) -> tuple[str, list[str]]:
    """
    Processa o prompt do usuário, expandindo:
      - $(comando)  -> executa comando interno e injeta a saída
      - `comando`   -> idem (sintaxe alternativa)
    """
    avisos: list[str] = []

    def _repl_dollar(match):
        expr = match.group(1)
        saida = _executar_comando_interno(expr)
        avisos.append(f"expandido: $({expr}) -> {len(saida)} chars")
        return saida

    anterior = None
    while anterior != prompt:
        anterior = prompt
        prompt = _re_interp.sub(r"\$\(([^()]*)\)", _repl_dollar, prompt)

    def _repl_backtick(match):
        expr = match.group(1)
        saida = _executar_comando_interno(expr)
        avisos.append(f"expandido: `{expr}` -> {len(saida)} chars")
        return saida

    prompt = _re_interp.sub(r"`([^`]*)`", _repl_backtick, prompt)

    return prompt, avisos


# ============================== PIPE DE ARQUIVO (< arquivo) ==============================

_RE_PIPE = _re_interp.compile(r"<\s*(\S+)")


def _processar_pipe(prompt: str) -> tuple[str, list[str]]:
    """
    Detecta `< arquivo` no prompt (pipe de arquivo estilo shell).
    Lê o arquivo e anexa o conteúdo como contexto.
    """
    avisos: list[str] = []

    def _repl(match):
        caminho_str = match.group(1)
        caminho = pathlib.Path(caminho_str)
        if not caminho.exists():
            avisos.append(f"pipe: arquivo não existe: {caminho_str}")
            return match.group(0)
        if caminho.is_dir():
            avisos.append(f"pipe: '{caminho_str}' é diretório (use ls)")
            return match.group(0)
        try:
            tamanho = caminho.stat().st_size
        except OSError as e:
            avisos.append(f"pipe: erro ao acessar {caminho_str}: {e}")
            return match.group(0)
        if tamanho > 2 * 1024 * 1024:
            avisos.append(
                f"pipe: arquivo grande ({_fmt_tamanho(tamanho)}), "
                f"usando só as primeiras 1000 linhas"
            )
            conteudo = ""
            try:
                with caminho.open("r", encoding="utf-8") as f:
                    for i, linha in enumerate(f):
                        if i >= 1000:
                            break
                        conteudo += linha
            except UnicodeDecodeError:
                with caminho.open("r", encoding="latin-1") as f:
                    for i, linha in enumerate(f):
                        if i >= 1000:
                            break
                        conteudo += linha
        else:
            try:
                conteudo = caminho.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                conteudo = caminho.read_text(encoding="latin-1")
            except OSError as e:
                avisos.append(f"pipe: erro ao ler {caminho_str}: {e}")
                return match.group(0)

        avisos.append(f"pipe: {caminho_str} ({_fmt_tamanho(tamanho)})")
        return f"\n\n--- conteúdo de {caminho.name} ---\n{conteudo}\n--- fim de {caminho.name} ---\n\n"

    prompt = _RE_PIPE.sub(_repl, prompt)
    return prompt, avisos


def preprocessar_prompt(prompt: str, mostrar_avisos: bool = True) -> str:
    """
    Pipeline completo de pré-processamento do prompt:
      1. Interpolação $(...) e `...`
      2. Pipe de arquivo < arquivo
    """
    avisos_total: list[str] = []

    prompt, av1 = _interpretar_prompt(prompt)
    avisos_total.extend(av1)

    prompt, av2 = _processar_pipe(prompt)
    avisos_total.extend(av2)

    if mostrar_avisos and avisos_total:
        for a in avisos_total:
            print(f"{C.DIM}  ↳ {a}{C.RESET}")

    return prompt


# ============================== EXTRAÇÃO E SAVE DE CÓDIGO ==============================

# Última resposta recebida (pra /save-code usar depois)
_ULTIMA_RESPOSTA: str = ""

# Regex pra capturar blocos ```lang\n...\n```
_RE_BLOCO_CODIGO = re.compile(
    r"```([a-zA-Z0-9_+#-]*)\s*\n(.*?)\n```",
    re.DOTALL,
)

# Regex pra detectar "salva em arquivo.py" / "save as arquivo.py" no prompt
_RE_SALVAR_EM = re.compile(
    r"(?:salv[ae]|save|escrev[ae]|escreve|write|grav[ae])\s+"
    r"(?:em|como|as|to|in|para)\s+`?([A-Za-z0-9_./\\-]+\.[A-Za-z0-9_]+)`?",
    re.IGNORECASE,
)


def _extrair_blocos_codigo(texto: str) -> list[dict]:
    """
    Retorna todos os blocos de código da resposta como:
        [{"linguagem": "python", "codigo": "...", "inicio": 12, "fim": 45}, ...]
    """
    if not texto:
        return []
    blocos = []
    for m in _RE_BLOCO_CODIGO.finditer(texto):
        blocos.append({
            "linguagem": m.group(1).lower() or "",
            "codigo": m.group(2),
            "inicio": m.start(),
            "fim": m.end(),
        })
    return blocos


def _extrair_arquivo_alvo(prompt: str) -> str | None:
    """
    Detecta "salva em arquivo.py" no prompt. Retorna o nome do arquivo ou None.
    """
    m = _RE_SALVAR_EM.search(prompt)
    if not m:
        return None
    return m.group(1).strip()


def _salvar_arquivo(caminho_str: str, conteudo: str) -> bool:
    """
    Salva conteudo em caminho_str. Faz backup .bak se já existir.
    Retorna True se ok.
    """
    caminho = pathlib.Path(caminho_str)
    try:
        if caminho.exists():
            bak = caminho.with_name(caminho.name + ".bak")
            # Se já existe .bak, sobrescreve (mantém apenas 1 nível)
            try:
                caminho.replace(bak)
                print(f"{C.DIM}  ↳ backup: {bak}{C.RESET}")
            except OSError as e:
                print(f"{C.YELLOW}[AVISO]{C.RESET} não consegui fazer backup: {e}")

        if caminho.parent and not caminho.parent.exists():
            caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(conteudo, encoding="utf-8")
        tam = len(conteudo.encode("utf-8"))
        linhas = conteudo.count("\n") + (1 if conteudo and not conteudo.endswith("\n") else 0)
        print(f"{C.BRIGHT_GREEN}[OK]{C.RESET} salvo em: {caminho} "
              f"({_fmt_tamanho(tam)}, {linhas} linhas)")
        return True
    except OSError as e:
        print(f"{C.RED}[ERRO]{C.RESET} falha ao salvar {caminho}: {e}")
        return False


def cmd_save_code(arg: str) -> None:
    """
    Salva o último (ou enésimo) bloco de código da última resposta num arquivo.
    Uso:
        /save-code arquivo.py            -> último bloco
        /save-code arquivo.py 2          -> 2º bloco (1-indexado)
        /save-code                       -> lista os blocos disponíveis
    """
    if not _ULTIMA_RESPOSTA:
        print(f"{C.YELLOW}[AVISO]{C.RESET} nenhuma resposta recente pra salvar.")
        return

    blocos = _extrair_blocos_codigo(_ULTIMA_RESPOSTA)
    if not blocos:
        print(f"{C.YELLOW}[AVISO]{C.RESET} a última resposta não tem blocos de código.")
        return

    # Sem argumento: lista o que tem
    if not arg.strip():
        print(f"{C.BOLD}Blocos de código na última resposta:{C.RESET}")
        for i, b in enumerate(blocos, start=1):
            linhas = b["codigo"].count("\n") + 1
            lang = b["linguagem"] or "(sem linguagem)"
            primeira = b["codigo"].splitlines()[0][:60] if b["codigo"] else ""
            print(f"  {C.BRIGHT_CYAN}[{i}]{C.RESET} "
                  f"{C.BOLD}{lang}{C.RESET}, {linhas} linhas  "
                  f"{C.DIM}· {primeira}{C.RESET}")
        print(f"\n{C.DIM}Use: /save-code <arquivo> [n]{C.RESET}")
        return

    partes = arg.split()
    alvo = partes[0]
    idx = 1
    if len(partes) > 1:
        try:
            idx = int(partes[1])
        except ValueError:
            print(f"{C.RED}[ERRO]{C.RESET} índice inválido: {partes[1]}")
            return

    if idx < 1 or idx > len(blocos):
        print(f"{C.RED}[ERRO]{C.RESET} índice {idx} fora do intervalo "
              f"(há {len(blocos)} bloco(s)).")
        return

    bloco = blocos[idx - 1]
    _salvar_arquivo(alvo, bloco["codigo"])


def _auto_save_se_pedido(prompt_original: str, resposta: dict) -> None:
    """
    Se o prompt original tinha "salva em <arquivo>", extrai o último
    bloco de código da resposta e salva automaticamente.
    """
    alvo = _extrair_arquivo_alvo(prompt_original)
    if not alvo:
        return

    texto = resposta.get("resposta", "")
    blocos = _extrair_blocos_codigo(texto)
    if not blocos:
        print(f"{C.YELLOW}[AVISO]{C.RESET} pedido de salvar em '{alvo}', "
              f"mas a resposta não tem bloco de código.")
        return

    bloco = blocos[-1]
    if len(blocos) > 1:
        print(f"{C.DIM}  ↳ {len(blocos)} blocos encontrados; salvando o último "
              f"(#{len(blocos)}) em {alvo}{C.RESET}")
    _salvar_arquivo(alvo, bloco["codigo"])


# ============================== LOOP INTERATIVO ==============================

def modo_interativo(session_inicial: str | None = None):
    """
    REPL de conversa com o DeepSeek. Aceita comandos "/..." entre prompts.
    """
    global _ULTIMA_RESPOSTA

    # Banner de entrada (respeita DSP_NO_BANNER)
    if not NO_BANNER:
        mostrar_banner()
        print(f"  {C.DIM}— DSP — modo interativo —{C.RESET}")
        print()

    session_atual: str | None = session_inicial
    new_flag = False

    while True:
        try:
            linha = input(_prompt_usuario(session_atual, new_flag))
        except (EOFError, KeyboardInterrupt):
            print(f"\n{C.DIM}saindo...{C.RESET}")
            return

        linha = linha.strip()
        if not linha:
            continue

        # ---------- Comandos ----------
        if linha.startswith("/") or linha.lower() in ("sair", "exit", "quit"):
            partes = linha.split(maxsplit=1)
            cmd = partes[0].lower()
            arg = partes[1].strip() if len(partes) > 1 else ""

            if cmd in ("/sair", "sair", "exit", "quit"):
                print(f"{C.DIM}saindo...{C.RESET}")
                return

            if cmd == "/help":
                _ajuda()
                continue

            if cmd == "/banner":
                mostrar_banner()
                continue

            if cmd == "/ls":
                cmd_ls(arg)
                continue

            if cmd == "/cat":
                cmd_cat(arg)
                continue

            if cmd == "/pwd":
                cmd_pwd()
                continue

            if cmd == "/cd":
                cmd_cd(arg)
                continue

            if cmd == "/head":
                cmd_head(arg)
                continue

            if cmd == "/tail":
                cmd_tail(arg)
                continue

            if cmd == "/clear":
                limpar_tela()
                continue

            if cmd == "/save-code":
                cmd_save_code(arg)
                continue

            if cmd == "/chats":
                try:
                    imprimir_chats()
                except RuntimeError as e:
                    print(f"{C.RED}[ERRO]{C.RESET} {e}")
                continue

            if cmd == "/health":
                try:
                    imprimir_health()
                except RuntimeError as e:
                    print(f"{C.RED}[ERRO]{C.RESET} {e}")
                continue

            if cmd == "/where":
                _mostrar_where()
                continue

            if cmd in ("/open", "/use", "/session"):
                if not arg:
                    print(f"{C.YELLOW}[AVISO]{C.RESET} uso: {cmd} <uuid|url>")
                    continue
                try:
                    sess = validar_session(arg)
                except ValueError as e:
                    print(f"{C.RED}[ERRO]{C.RESET} {e}")
                    continue
                try:
                    r = api_open(sess)
                except RuntimeError as e:
                    print(f"{C.RED}[ERRO]{C.RESET} {e}")
                    continue
                session_atual = r.get("chat_id") or sess
                new_flag = False
                print(f"{C.BRIGHT_GREEN}[OK]{C.RESET} aberto: {r.get('url')}")
                print(f"     {C.DIM}chat_id:{C.RESET} {r.get('chat_id')}")
                print(f"     {C.DIM}título:{C.RESET}  {r.get('titulo')}")
                continue

            if cmd == "/reset":
                if not arg:
                    print(f"{C.YELLOW}[AVISO]{C.RESET} uso: /reset <uuid|url>")
                    continue
                try:
                    sess = validar_session(arg)
                    r = api_reset(sess)
                except (ValueError, RuntimeError) as e:
                    print(f"{C.RED}[ERRO]{C.RESET} {e}")
                    continue
                print(f"{C.BRIGHT_GREEN}[OK]{C.RESET} removido do índice: {r.get('chat_id')}")
                if session_atual and _resolver_chat_id_simples(session_atual) == r.get("chat_id"):
                    session_atual = None
                continue

            if cmd == "/new":
                if arg:
                    try:
                        prompt_exp = preprocessar_prompt(arg)
                        r = chamar_send_com_spinner(prompt_exp, session=None, new=True)
                        imprimir_resposta(r)
                        _ULTIMA_RESPOSTA = r.get("resposta", "")
                        _auto_save_se_pedido(arg, r)
                        session_atual = r.get("chat_id") or None
                        new_flag = False
                    except RuntimeError as e:
                        print(f"{C.RED}[ERRO]{C.RESET} {e}")
                else:
                    new_flag = True
                    print(f"{C.DIM}próxima mensagem será em nova conversa...{C.RESET}")
                continue

            print(f"{C.YELLOW}[AVISO]{C.RESET} comando desconhecido: {cmd}. "
                  f"Use {C.BRIGHT_CYAN}/help{C.RESET}.")
            continue

        # ---------- Prompt normal ----------
        prompt_expandido = preprocessar_prompt(linha)
        try:
            r = chamar_send_com_spinner(
                prompt_expandido,
                session=None if new_flag else session_atual,
                new=new_flag,
            )
            imprimir_resposta(r)
            _ULTIMA_RESPOSTA = r.get("resposta", "")
            _auto_save_se_pedido(linha, r)
            session_atual = r.get("chat_id") or session_atual
            new_flag = False
        except RuntimeError as e:
            print(f"{C.RED}[ERRO]{C.RESET} {e}")


# ============================== MAIN ==============================

def main():
    p = argparse.ArgumentParser(
        prog="ia.py",
        description="Cliente CLI + modo interativo para a DSP API (DeepSeekProxy). "
                    "Um único usuário; o que muda é o chat_id.",
        epilog="Sem argumentos, entra em modo interativo (REPL). "
               "Use --help para ver os comandos do REPL via /help dentro do loop.",
    )
    p.add_argument("prompt_pos", nargs="?",
                   help="Prompt (posicional). Equivale a --prompt.")
    p.add_argument("--prompt", "-p", help="Prompt a enviar (modo one-shot).")
    p.add_argument("--session", "-s",
                   help="UUID ou URL do DeepSeek. Sem isso, usa o chat ativo.")
    p.add_argument("--new", "-n", dest="new", action="store_true",
                   help="Força nova conversa (vai pra URL_HOME, envia e salva "
                        "o novo chat_id).")
    p.add_argument("--interactive", "-i", action="store_true",
                   help="Força o modo interativo (mesmo se outros args vierem).")
    p.add_argument("--chats", action="store_true", help="Lista conversas.")
    p.add_argument("--health", action="store_true", help="Status da API.")
    p.add_argument("--open", metavar="UUID_OU_URL",
                   help="Abre a conversa e marca como ativa.")
    p.add_argument("--resolve", metavar="UUID_OU_URL",
                   help="Diagnóstico de resolução.")
    p.add_argument("--reset", metavar="UUID_OU_URL",
                   help="Remove do índice.")
    p.add_argument("--json", action="store_true", help="Saída em JSON (one-shot).")
    p.add_argument("--raw", action="store_true", help="Só a resposta (one-shot).")

    args = p.parse_args()

    # Banner de entrada no modo one-shot (respeita DSP_NO_BANNER)
    if not NO_BANNER and not args.raw and not args.json:
        mostrar_banner()

    # ---- Modos "não interativos" que não precisam de prompt ----
    try:
        if args.health:
            imprimir_health()
            return
        if args.chats:
            imprimir_chats()
            return
        if args.resolve:
            r = api_resolve(args.resolve)
            print(json.dumps(r, indent=2, ensure_ascii=False))
            return
        if args.open:
            sess = validar_session(args.open)
            r = api_open(sess)
            if args.json:
                print(json.dumps(r, indent=2, ensure_ascii=False))
            else:
                print(f"{C.BRIGHT_GREEN}[OK]{C.RESET} aberto: {r.get('url')}")
                print(f"     {C.DIM}chat_id:{C.RESET} {r.get('chat_id')}")
                print(f"     {C.DIM}título:{C.RESET}  {r.get('titulo')}")
            return
        if args.reset:
            sess = validar_session(args.reset)
            r = api_reset(sess)
            if args.json:
                print(json.dumps(r, indent=2, ensure_ascii=False))
            else:
                print(f"{C.BRIGHT_GREEN}[OK]{C.RESET} removido do índice: {r.get('chat_id')}")
            return
    except (ValueError, RuntimeError) as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}", file=sys.stderr)
        sys.exit(1)

    # ---- Decide entre modo interativo e one-shot ----
    prompt = args.prompt if args.prompt is not None else args.prompt_pos
    sem_prompt = (prompt is None)

    if args.interactive or sem_prompt:
        sess_inicial = None
        if args.session:
            try:
                sess_inicial = validar_session(args.session)
            except ValueError as e:
                print(f"{C.RED}[ERRO]{C.RESET} {e}", file=sys.stderr)
                sys.exit(1)
        modo_interativo(session_inicial=sess_inicial)
        return

    # ---- One-shot com prompt ----
    try:
        sess = validar_session(args.session)
        prompt_expandido = preprocessar_prompt(prompt)
        r = chamar_send_com_spinner(prompt_expandido, session=sess, new=args.new)
        _ULTIMA_RESPOSTA = r.get("resposta", "")
        _auto_save_se_pedido(prompt, r)
    except (ValueError, RuntimeError) as e:
        print(f"{C.RED}[ERRO]{C.RESET} {e}", file=sys.stderr)
        sys.exit(1)

    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.raw:
        print(r.get("resposta", ""))
    else:
        imprimir_resposta(r)


if __name__ == "__main__":
    main()
