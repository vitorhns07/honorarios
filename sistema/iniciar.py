"""Honorarios.exe: confere se tem versao nova no GitHub, atualiza e abre o programa.

- Os DADOS (sistema/dados) nunca sao baixados nem enviados: so o programa (codigo e telas).
- O endereco fica em sistema/atualizacao.cfg (uma linha). Sem esse arquivo, nao atualiza.
- Sem internet ou se der qualquer erro, abre a versao que ja esta no computador.
"""
import json
import os
import runpy
import sys
import tempfile
import urllib.request
from pathlib import Path

# o servidor e executado a partir do arquivo servidor.py; estes imports garantem que o
# .exe leve junto tudo o que ele usa (e um pouco mais, para melhorias futuras)
import csv, ctypes, datetime, email, hashlib, html, http.server, io, math, re, shutil, socket  # noqa: F401,E401
import ssl, subprocess, threading, time, unicodedata, urllib.parse, uuid, webbrowser, zipfile  # noqa: F401,E401
import xml.sax.saxutils, xml.etree.ElementTree, base64, calendar, decimal, locale, string  # noqa: F401,E401

PASTA = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RAIZ = PASTA.parent
CFG = PASTA / "atualizacao.cfg"
VERSAO_LOCAL = PASTA / "versao.txt"


def log(msg):
    try:
        with open(PASTA / "dados" / "atualizacao.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%d/%m/%Y %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def baixar(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "Honorarios", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def atualizar():
    if not CFG.exists():
        return
    base = CFG.read_text(encoding="utf-8").strip().rstrip("/")
    if not base.startswith("https://"):
        return
    try:
        local = int((VERSAO_LOCAL.read_text(encoding="utf-8").strip() or "0")) if VERSAO_LOCAL.exists() else 0
    except ValueError:
        local = 0
    try:
        man = json.loads(baixar(f"{base}/atualizacao.json?t={int(time.time())}").decode("utf-8"))
        remota = int(man.get("versao") or 0)
    except Exception as e:
        log(f"sem conferir atualizacao: {e}")
        return
    if remota <= local:
        return
    arquivos = [a for a in man.get("arquivos", []) if a.startswith("sistema/") and "/dados/" not in a and ".." not in a]
    tmp = Path(tempfile.mkdtemp(prefix="hon_atualiza_"))
    try:
        for a in arquivos:                      # baixa tudo primeiro; so troca se baixou tudo certo
            destino = tmp / a
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(baixar(f"{base}/{a}", timeout=20))
        for a in arquivos:
            alvo = RAIZ / a
            if alvo.suffix.lower() == ".exe":
                continue                        # o .exe nao se troca enquanto esta aberto
            alvo.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp / a, alvo)
        VERSAO_LOCAL.write_text(str(remota), encoding="utf-8")
        log(f"atualizado da versao {local} para {remota} ({len(arquivos)} arquivos)")
    except Exception as e:
        log(f"falhou ao atualizar para {remota}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    os.chdir(PASTA)
    atualizar()
    sys.argv = [str(PASTA / "servidor.py")] + sys.argv[1:]
    runpy.run_path(str(PASTA / "servidor.py"), run_name="__main__")


if __name__ == "__main__":
    main()
