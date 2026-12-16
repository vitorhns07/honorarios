# -*- coding: utf-8 -*-
"""
Honorarios - controle dos honorarios contabeis das empresas (Cristal Contabilidade).
Servidor local + janela do aplicativo (Edge em modo app). Dados em dados/honorarios.json.

- Honorario mensal por competencia (ex.: referente a 11/2026, pago em 12/2026)
- 13o honorario do ano
- Pagamento total ou parcial, recibo em PDF numerado, cobranca por WhatsApp / e-mail
- Reajuste por percentual
"""
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

# quando vira Honorarios.exe (PyInstaller), a pasta e a do .exe (onde ficam ui/ e dados/)
PASTA = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RAIZ = PASTA.parent
UI = PASTA / "ui"
DADOS = PASTA / "dados"
RECIBOS = RAIZ / "Recibos"
PLANILHAS = RAIZ / "Planilhas"
ARQ = DADOS / "honorarios.json"
PORTA = 8767
VERSAO = "1.8 (13o so em novembro)"
trava = threading.Lock()

CFG_PADRAO = {"escritorio": "CRISTAL CONTABILIDADE", "cnpj": "11.028.336/0001-89", "cidade": "Cuiabá - MT",
              "dia_venc": 10, "dia_venc_13": 20, "pix": "", "forma_padrao": "PIX",
              "msg_cobranca": "Olá{contato}, tudo bem? Aqui é da {escritorio}. Consta em aberto: {itens}. "
                              "Total: R$ {total}.{pix} Se já pagou, desconsidere e nos envie o comprovante. Obrigado!"}


# ----------------------------------------------------------------- dados
def hoje():
    return dt.date.today().isoformat()


GRUPO_PADRAO = "Brasil Beach"


def ler():
    try:
        d = json.loads(ARQ.read_text(encoding="utf-8"))
    except Exception:
        d = carga_inicial()
        gravar(d)
    d.setdefault("config", {})
    for k, v in CFG_PADRAO.items():
        d["config"].setdefault(k, v)
    d.setdefault("empresas", [])
    d.setdefault("lanc", [])
    d.setdefault("reajustes", [])
    d.setdefault("seq_recibo", 0)
    # grupos de clientes: quem ja estava cadastrado e do grupo Brasil Beach
    if not d.get("grupos"):
        d["grupos"] = [GRUPO_PADRAO]
    for e in d["empresas"]:
        if not e.get("grupo"):
            e["grupo"] = GRUPO_PADRAO
    return d


def gravar(d):
    DADOS.mkdir(parents=True, exist_ok=True)
    tmp = ARQ.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ARQ)
    # copia de seguranca: uma por dia (guarda 60)
    bk = DADOS / "backup"
    bk.mkdir(exist_ok=True)
    alvo = bk / f"honorarios_{dt.date.today():%Y%m%d}.json"
    try:
        shutil.copyfile(ARQ, alvo)
        velhos = sorted(bk.glob("honorarios_*.json"))[:-60]
        for v in velhos:
            v.unlink()
    except Exception:
        pass


def novo_id():
    return uuid.uuid4().hex[:10]


def venc_padrao(comp, dia):
    """Honorario da competencia AAAA-MM vence no mes seguinte, no dia escolhido."""
    a, m = map(int, comp.split("-"))
    a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    dia = max(1, min(int(dia or 10), 28))
    return f"{a:04d}-{m:02d}-{dia:02d}"


def carga_inicial():
    """Lista da folha 'Referente a 11/2026 - paga em 12/2026' (honorario e 13o, com os OK)."""
    d = {"config": dict(CFG_PADRAO), "empresas": [], "lanc": [], "reajustes": [], "seq_recibo": 0}
    try:
        lista = json.loads((PASTA / "lista_inicial.json").read_text(encoding="utf-8"))
    except Exception:
        return d
    for r in lista:
        nome = r["nome"].strip()
        m = re.match(r"^(.*?)\s*\((.*)\)\s*$", nome)
        contato = ""
        if m:
            partes = re.findall(r"\(([^)]*)\)", nome)
            contato = ""            # o que esta entre parenteses nem sempre e a pessoa (ex.: cidade)
        e = {"id": novo_id(), "nome": nome, "contato": contato, "cnpj": "", "whatsapp": "", "email": "",
             "valor": r["hon"], "ativo": True, "obs": ""}
        d["empresas"].append(e)
        pag = [{"data": "", "valor": r["hon"], "forma": "anotado na folha", "recibo": None}] if r["pago_hon"] else []
        d["lanc"].append({"id": novo_id(), "emp": e["id"], "tipo": "hon", "comp": "2026-11", "valor": r["hon"],
                          "venc": "2026-12-10", "pagos": pag,
                          "obs": r["obs"] if r["obs"].startswith("honor") else ""})
        if r["dec"] > 0:
            pag13 = [{"data": "", "valor": r["pago13"], "forma": "anotado na folha", "recibo": None}] if r["pago13"] else []
            d["lanc"].append({"id": novo_id(), "emp": e["id"], "tipo": "13", "comp": "2026-12", "valor": r["dec"],
                              "venc": "2026-12-20", "pagos": pag13,
                              "obs": r["obs"] if r["obs"].startswith("13") else ""})
    return d


def ordem(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").upper()


def pago_de(l):
    return round(sum(float(p.get("valor") or 0) for p in l.get("pagos", [])), 2)


# ----------------------------------------------------------------- valor por extenso (recibo)
UN = ["", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze", "treze",
      "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"]
DZ = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"]
CT = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos",
      "novecentos"]


def _ate_mil(n):
    if n == 0:
        return ""
    if n == 100:
        return "cem"
    c, r = divmod(n, 100)
    p = [CT[c]] if c else []
    if r:
        if r < 20:
            p.append(UN[r])
        else:
            d, u = divmod(r, 10)
            p.append(DZ[d] + (" e " + UN[u] if u else ""))
    return " e ".join(p)


def extenso(valor):
    valor = round(float(valor), 2)
    reais, cent = int(valor), int(round((valor - int(valor)) * 100))
    grupos = []                       # (texto, numero do grupo)
    mi, resto = divmod(reais, 1_000_000)
    mil, un = divmod(resto, 1000)
    if mi:
        grupos.append((_ate_mil(mi) + (" milhão" if mi == 1 else " milhões"), mi))
    if mil:
        grupos.append(("mil" if mil == 1 else _ate_mil(mil) + " mil", mil))
    if un:
        grupos.append((_ate_mil(un), un))
    txt = ""
    for i, (g, n) in enumerate(grupos):
        if i == 0:
            txt = g
        else:
            txt += (" e " if (n < 100 or n % 100 == 0) else " ") + g
    if reais:
        txt += " de reais" if (mi and not mil and not un) else (" real" if reais == 1 else " reais")
    if cent:
        txt += (" e " if reais else "") + _ate_mil(cent) + (" centavo" if cent == 1 else " centavos")
    return txt or "zero reais"


def brl(v):
    return f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def comp_txt(l):
    if l["tipo"] == "13":
        return f"13º honorário {l['comp'][:4]}"
    a, m = l["comp"].split("-")
    return f"honorário {m}/{a}"


def data_br(iso):
    try:
        return dt.date.fromisoformat(iso).strftime("%d/%m/%Y")
    except Exception:
        return iso or ""


# ----------------------------------------------------------------- recibo em PDF
def achar_edge():
    for c in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
              os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
              r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome"):
        if os.path.exists(c):
            return c
    return None


def gerar_recibo(d, l, idx):
    e = next(x for x in d["empresas"] if x["id"] == l["emp"])
    p = l["pagos"][idx]
    cfg = d["config"]
    if not p.get("recibo"):
        d["seq_recibo"] += 1
        p["recibo"] = d["seq_recibo"]
    num = p["recibo"]
    data_pag = data_br(p.get("data")) or data_br(hoje())
    a = dt.date.fromisoformat(p["data"]) if p.get("data") else dt.date.today()
    meses = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
             "novembro", "dezembro"]
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    parcial = pago_de(l) < float(l["valor"]) - 0.005
    html = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Recibo {num}</title>
<style>@page {{ size: A4; margin: 18mm; }} body {{ font: 13pt 'Segoe UI', Arial, sans-serif; color:#111; }}
.box {{ border: 2px solid #222; padding: 22px 28px; }} h1 {{ font-size: 22pt; margin: 0; letter-spacing: 2px; }}
.topo {{ display:flex; justify-content:space-between; align-items:flex-start; border-bottom:1px solid #999; padding-bottom:10px; margin-bottom:18px }}
.valor {{ font-size: 18pt; font-weight: 700; border:1px solid #222; padding:6px 14px; }}
p {{ line-height: 1.7; }} .ass {{ margin-top: 70px; text-align:center; }} .ass div {{ border-top:1px solid #222; width: 60%; margin: 0 auto; padding-top:6px; }}
.peq {{ font-size: 10pt; color:#444; }}</style></head><body><div class="box">
<div class="topo"><div><h1>RECIBO</h1><div class="peq">Nº {num:05d}</div></div><div class="valor">R$ {brl(p['valor'])}</div></div>
<p>Recebemos de <b>{esc(e['nome'])}</b>{(' (CNPJ/CPF ' + esc(e['cnpj']) + ')') if e.get('cnpj') else ''} a importância de
<b>R$ {brl(p['valor'])}</b> ({esc(extenso(p['valor']))}), referente ao <b>{esc(comp_txt(l))}</b> — serviços contábeis{' (pagamento parcial)' if parcial else ''}.</p>
<p>Forma de pagamento: {esc(p.get('forma') or '-')}. Data do pagamento: {data_pag}.</p>
<p>Para clareza, firmamos o presente.</p>
<p style="text-align:right">{esc(cfg['cidade'])}, {a.day} de {meses[a.month - 1]} de {a.year}.</p>
<div class="ass"><div><b>{esc(cfg['escritorio'])}</b><br><span class="peq">CNPJ {esc(cfg['cnpj'])}</span></div></div>
</div></body></html>"""
    RECIBOS.mkdir(parents=True, exist_ok=True)
    base = re.sub(r'[^A-Za-z0-9À-ÿ ._-]+', '', e["nome"])[:50].strip()
    arq_html = DADOS / f"recibo_{num}.html"
    arq_html.write_text(html, encoding="utf-8")
    pdf = RECIBOS / f"Recibo {num:05d} - {base} - {comp_txt(l).replace('/', '-')}.pdf"
    exe = achar_edge()
    ok = False
    if exe:
        try:
            subprocess.run([exe, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={pdf}", arq_html.as_uri()], timeout=60,
                           creationflags=0x08000000 if os.name == "nt" else 0,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ok = pdf.exists()
        except Exception:
            ok = False
    return (pdf if ok else arq_html), num


def abrir(caminho_ou_url):
    try:
        if os.name == "nt":
            os.startfile(str(caminho_ou_url))
        else:
            webbrowser.open(str(caminho_ou_url))
    except Exception:
        webbrowser.open(str(caminho_ou_url))


# ----------------------------------------------------------------- planilha (.xlsx sem bibliotecas)
def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def escrever_xlsx(caminho, titulo, cab, linhas, larguras, totais=None):
    """linhas: listas de valores (str ou numero). Numeros com 'R$' ficam em formato de moeda.
    totais: indices das colunas que levam SOMA no fim."""
    import zipfile
    from xml.sax.saxutils import escape as x
    def cel(ref, v, estilo):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}" s="{estilo or 2}"><v>{v}</v></c>'
        if isinstance(v, str) and v.startswith("="):
            return f'<c r="{ref}" s="{estilo or 2}"><f>{x(v[1:])}</f></c>'
        return f'<c r="{ref}" t="inlineStr" s="{estilo}"><is><t xml:space="preserve">{x(str(v or ""))}</t></is></c>'
    rows = [f'<row r="1"><c r="A1" t="inlineStr" s="3"><is><t>{x(titulo)}</t></is></c></row>']
    rows.append('<row r="3">' + "".join(cel(f"{_col(i)}3", c, 1) for i, c in enumerate(cab)) + "</row>")
    n = 4
    for ln in linhas:
        rows.append(f'<row r="{n}">' + "".join(cel(f"{_col(i)}{n}", v, 0) for i, v in enumerate(ln)) + "</row>")
        n += 1
    if totais and linhas:
        cels = [cel(f"A{n}", "TOTAL", 1)]
        for i in totais:
            cels.append(cel(f"{_col(i)}{n}", f"=SUM({_col(i)}4:{_col(i)}{n - 1})", 4))
        rows.append(f'<row r="{n}">' + "".join(cels) + "</row>")
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(larguras))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
             f'<cols>{cols}</cols><sheetData>{"".join(rows)}</sheetData>'
             f'<autoFilter ref="A3:{_col(len(cab) - 1)}{max(3, n - 1)}"/></worksheet>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="1"><numFmt numFmtId="164" formatCode="&quot;R$&quot; #,##0.00"/></numFmts>'
              '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font>'
              '<font><b/><sz val="14"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFE7E1D3"/></patternFill></fill></fills>'
              '<borders count="2"><border/><border><bottom style="thin"><color rgb="FF999999"/></bottom></border></borders>'
              '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="5">'
              '<xf/>'
              '<xf fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1"/>'
              '<xf numFmtId="164" applyNumberFormat="1"/>'
              '<xf fontId="2" applyFont="1"/>'
              '<xf numFmtId="164" fontId="1" fillId="2" applyNumberFormat="1" applyFont="1" applyFill="1"/>'
              '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets><sheet name="Honorarios" sheetId="1" r:id="rId1"/></sheets>'
                   '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
                   f'Honorarios!$A$3:${_col(len(cab) - 1)}${max(3, n - 1)}</definedName></definedNames></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/styles.xml", styles)


# ----------------------------------------------------------------- planilha em PDF (HTML -> Edge)
def _esc(s):
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _pill(txt):
    t = (txt or "").lower()
    cls = "ok" if t.startswith("pago") or t == "ok" or t == "ativa" else "atr" if t.startswith("atras") or t == "em atraso" else \
        "par" if t.startswith("parc") else "abe" if t.startswith("em aberto") else "neu"
    return f'<span class="pill {cls}">{"✓ " if cls == "ok" and t == "ok" else ""}{_esc(txt)}</span>'


SITUACOES = ("OK", "Em atraso", "Não paga", "Pago", "Atrasado", "Parcial", "Em aberto", "Ativa", "Inativa")


def escrever_pdf(caminho, titulo, subtitulo, cab, linhas, totais=None, grupos=None, resumo=None, item="empresa", grande=False):
    """Gera um relatorio A4 deitado, com cabecalho, cartoes de resumo e tabela zebrada.
    grupos: [(rotulo, n_colunas), ...] para a linha de cima do cabecalho.
    resumo: [(rotulo, valor_grande, detalhe, cor)]"""
    if not grupos and not grande and linhas:   # tira colunas sem nada preenchido
        manter = [i for i in range(len(cab)) if i == 0 or any(ln[i] not in ("", None, "-") for ln in linhas)]
        if len(manter) < len(cab):
            novo_i = {v: k for k, v in enumerate(manter)}
            totais = [novo_i[i] for i in (totais or []) if i in novo_i]
            cab = [cab[i] for i in manter]
            linhas = [[ln[i] for i in manter] for ln in linhas]
    totais = set(totais or [])
    cfg_logo = UI / "logo_cristal.svg"
    try:
        logo = cfg_logo.read_text(encoding="utf-8")
        logo = re.sub(r"<\?xml[^>]*>", "", logo)
    except Exception:
        logo = ""
    moeda = set()
    for ln in linhas:
        for i, v in enumerate(ln):
            if isinstance(v, (int, float)) and not isinstance(v, bool) and "dias" not in cab[i].lower():
                moeda.add(i)
    seps = set()
    if grupos:
        pos = 0
        for r, n in grupos:
            if pos:
                seps.add(pos)
            pos += n
    def td(i, v):
        h = td_(i, v)
        return h.replace("<td", '<td data-s="1"', 1) if i in seps else h
    def td_(i, v):
        if v == "" or v is None:
            return '<td class="vz">—</td>' if i in moeda else "<td></td>"
        if i in moeda:
            return f'<td class="num">{brl(v)}</td>'
        if isinstance(v, (int, float)):
            return f'<td class="num">{v}</td>'
        if any(str(v).startswith(x) for x in SITUACOES):
            return f'<td class="sit">{_pill(v)}</td>'
        if v == "-":
            return '<td class="vz">—</td>'
        return f"<td>{_esc(v)}</td>"
    corpo = []
    for ln in linhas:
        cls = ""
        sits = [str(v) for v in ln if isinstance(v, str) and any(v.startswith(x) for x in SITUACOES)]
        if sits and all(x.startswith("Pago") or x == "OK" or x == "-" for x in sits):
            cls = ' class="quitado"'
        corpo.append(f"<tr{cls}>" + "".join(td(i, v) for i, v in enumerate(ln)) + "</tr>")
    def th(i, c):
        return f'<th class="{"num" if i in moeda else ("c" if i else "")}"{' data-s="1"' if i in seps else ""}>{_esc(c)}</th>'
    cab_html = ""
    if grupos:
        cab_html += '<tr class="grp">' + "".join(
            f'<th colspan="{n}" class="{"g" if r else ""}"{' data-s="1"' if j else ""}>{_esc(r)}</th>' for j, (r, n) in enumerate(grupos)) + "</tr>"
    cab_html += "<tr>" + "".join(th(i, c) for i, c in enumerate(cab)) + "</tr>"
    rod = ""
    if totais:
        cel = []
        for i in range(len(cab)):
            if i == 0:
                cel.append(f'<td>Total · {len(linhas)} {item if len(linhas) == 1 else item + "s"}</td>')
            elif i in totais:
                soma = sum(float(ln[i]) for ln in linhas if isinstance(ln[i], (int, float)))
                cel.append(f'<td class="num"{' data-s="1"' if i in seps else ""}>{brl(soma)}</td>')
            else:
                cel.append(f'<td{' data-s="1"' if i in seps else ""}></td>')
        rod = "<tfoot><tr>" + "".join(cel) + "</tr></tfoot>"
    cards = ""
    if resumo:
        cards = '<section class="cards">' + "".join(
            f'<div class="card {cor}"><div class="rot">{_esc(r)}</div><div class="big">{_esc(v)}</div>'
            f'<div class="det">{_esc(dd)}</div></div>' for r, v, dd, cor in resumo) + "</section>"
    agora = dt.datetime.now().strftime("%d/%m/%Y às %H:%M")
    html = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>{_esc(titulo)}</title>
<style>
@page {{ size: A4 landscape; margin: 11mm 11mm 13mm;
  @bottom-left {{ content: "{_esc(CFG_ESC())} · gerado em {agora}"; font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7A8699; }}
  @bottom-right {{ content: "Página " counter(page) " de " counter(pages); font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7A8699; }} }}
* {{ box-sizing: border-box; }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{ margin: 0; font: 9pt 'Segoe UI', 'Helvetica Neue', Arial, sans-serif; color: #1B2533; }}
header {{ display: flex; align-items: center; gap: 16px; background: #0E1B2C; color: #fff; border-radius: 10px;
  padding: 14px 20px; position: relative; overflow: hidden; }}
header::after {{ content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 4px; background: #C8A24A; }}
header .logo {{ width: 178px; height: 48px; flex: none; background: #fff; border-radius: 9px; padding: 4px 10px; }}
header .logo svg {{ width: 100%; height: 100%; }}
header .t {{ flex: 1; }}
header h1 {{ margin: 0; font-size: 16pt; font-weight: 650; letter-spacing: .2px; }}
header .sub {{ margin-top: 3px; color: #C9D3E1; font-size: 9pt; }}
header .esc {{ text-align: right; font-size: 8.5pt; color: #C9D3E1; line-height: 1.45; }}
header .esc b {{ color: #fff; font-size: 10pt; letter-spacing: .4px; }}
.cards {{ display: grid; grid-template-columns: repeat({len(resumo or [1])}, 1fr); gap: 10px; margin: 12px 0 12px; }}
.card {{ border: 1px solid #DCE3EC; border-left: 4px solid #1F4E8C; border-radius: 8px; padding: 9px 13px; background: #fff; }}
.card.verde {{ border-left-color: #1E7B4A; }} .card.vermelho {{ border-left-color: #B3261E; }} .card.ouro {{ border-left-color: #C8A24A; }}
.card .rot {{ font-size: 7.8pt; color: #5B6B80; font-weight: 600; }}
.card .big {{ font-size: 14.5pt; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; color: #0E1B2C; }}
.card.verde .big {{ color: #1E7B4A; }} .card.vermelho .big {{ color: #B3261E; }}
.card .det {{ font-size: 7.8pt; color: #5B6B80; margin-top: 1px; }}
table {{ width: 100%; border-collapse: separate; border-spacing: 0; margin-top: {"0" if resumo else "12px"}; }}
thead {{ display: table-header-group; }} tfoot {{ display: table-row-group; }}
tr {{ break-inside: avoid; }}
th {{ background: #1F4E8C; color: #fff; font-size: 7.8pt; font-weight: 600; text-align: left; padding: 6px 8px; white-space: nowrap; }}
tr.grp th {{ background: #0E1B2C; color: #E9D9AE; font-size: 7.6pt; text-align: center; padding: 4px 8px; }}
tr.grp th:not(.g) {{ background: #0E1B2C; }}
thead tr:first-child th:first-child {{ border-top-left-radius: 7px; }} thead tr:first-child th:last-child {{ border-top-right-radius: 7px; }}
td {{ padding: 5px 8px; border-bottom: 1px solid #E6EBF2; vertical-align: middle; }}
tbody tr:nth-child(even) td {{ background: #F5F8FC; }}
td:first-child {{ font-weight: 600; color: #0E1B2C; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.vz {{ color: #A9B4C2; text-align: center; }}
td.sit {{ white-space: nowrap; }}
[data-s] {{ border-left: 1.5px solid #C5D0DE; }} th[data-s] {{ border-left-color: #5F80AD; }} tfoot td[data-s] {{ border-left: 1.5px solid #34445C; }}
.pill {{ display: inline-block; padding: 1.5px 8px; border-radius: 99px; font-size: 7.4pt; font-weight: 600; }}
.pill.ok {{ background: #E3F3EA; color: #1E7B4A; }} .pill.atr {{ background: #FBE6E4; color: #B3261E; }}
.pill.par {{ background: #FFF1D6; color: #8A5A00; }} .pill.abe {{ background: #EAF0F8; color: #1F4E8C; }}
.pill.neu {{ background: #EEF0F3; color: #5B6B80; }}
tfoot td {{ background: #0E1B2C !important; color: #fff; font-weight: 700; border: 0; padding: 7px 8px; }}
tfoot td:first-child {{ color: #E9D9AE; border-bottom-left-radius: 7px; }} tfoot td:last-child {{ border-bottom-right-radius: 7px; }}
{CSS_GRANDE if grande else ""}</style></head><body>
<header><div class="logo">{logo}</div><div class="t"><h1>{_esc(titulo)}</h1><div class="sub">{("Grupo " + _esc(_GRUPO["v"]) + " · ") if _GRUPO["v"] else ""}{_esc(subtitulo)}</div></div>
<div class="esc"><b>{_esc(CFG_ESC())}</b><br>Gerado em {agora}</div></header>
{cards}
<table><thead>{cab_html}</thead><tbody>{"".join(corpo)}</tbody>{rod}</table>
</body></html>"""
    arq_html = DADOS / "planilha_pdf.html"
    arq_html.write_text(html, encoding="utf-8")
    if _SO_HTML["v"]:                      # Ctrl+P na tela: so devolve a pagina para imprimir
        return arq_html
    exe = achar_edge()
    if exe:
        try:
            if caminho.exists():
                caminho.unlink()
            subprocess.run([exe, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={caminho}", arq_html.as_uri()], timeout=90,
                           creationflags=0x08000000 if os.name == "nt" else 0,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if caminho.exists():
                return caminho
        except Exception:
            pass
    alt = caminho.with_suffix(".html")
    shutil.copyfile(arq_html, alt)
    return alt


CSS_GRANDE = """
@page { size: A4 portrait; margin: 12mm 13mm 14mm; }
body { font-size: 12pt; }
header h1 { font-size: 17pt; white-space: nowrap; } header .sub { font-size: 10.5pt; }
header .logo { width: 150px; height: 44px; } header .esc { display: none; }
.card { padding: 12px 16px; } .card .rot { font-size: 10pt; } .card .big { font-size: 19pt; } .card .det { font-size: 9.5pt; }
th { font-size: 10.5pt; padding: 9px 12px; }
td { padding: 6.5px 12px; border-bottom: 1px solid #D5DDE8; }
.pill { font-size: 9.2pt; padding: 3px 9px; }
td.num { font-weight: 600; font-size: 12pt; }
tfoot td { font-size: 12pt; padding: 10px 12px; }
table { table-layout: fixed; }
th:nth-child(1) { width: 42%; }
th.c { width: 13%; text-align: center; } td.sit { text-align: center; padding-left: 3px; padding-right: 3px; }
th.num { width: 13%; }
th:last-child { width: 19%; }
th { border-left: 0; } td:first-child { font-size: 11pt; }
th:last-child, td:last-child { border-left: 1px solid #D5DDE8; }
td:last-child { font-size: 9.5pt; color: #3A4A5E; text-align: left; font-weight: 400; }
th:last-child { border-left-color: #5F80AD; text-align: left; }
tfoot td:last-child { border-left-color: #34445C; }
tr.quitado td.num { color: #8C99AA; font-weight: 500; }
"""


def area_de_trabalho():
    """Pasta da Area de Trabalho do Windows (funciona tambem quando ela esta no OneDrive)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    for c in (Path.home() / "OneDrive" / "Área de Trabalho", Path.home() / "Desktop", Path.home() / "Área de Trabalho"):
        if c.is_dir():
            return c
    return PLANILHAS


_CFG_ESC = {"v": "CRISTAL CONTABILIDADE"}
_GRUPO = {"v": ""}
_SO_HTML = {"v": False}


def CFG_ESC():
    return _CFG_ESC["v"]


def situacao_txt(l):
    if float(l["valor"]) < 0.005:
        return "Não paga"
    if pago_de(l) >= float(l["valor"]) - 0.005:
        return "Pago"
    if l["venc"] < hoje():
        return "Atrasado" + (" (parcial)" if pago_de(l) else "")
    return "Parcial" if pago_de(l) else "Em aberto"


def gerar_planilha(d, tipo, comp, formato="xlsx"):
    _CFG_ESC["v"] = d["config"].get("escritorio") or "CRISTAL CONTABILIDADE"
    pdf = formato == "pdf"
    emps = {e["id"]: e for e in d["empresas"]}
    PLANILHAS.mkdir(parents=True, exist_ok=True)
    agora = dt.datetime.now().strftime("%d-%m-%Y %Hh%M")
    if tipo == "mes":
        ano = comp[:4]
        hon = {l["emp"]: l for l in d["lanc"] if l["tipo"] == "hon" and l["comp"] == comp}
        dec = {l["emp"]: l for l in d["lanc"] if l["tipo"] == "13" and l["comp"][:4] == ano} if comp[5:] == "11" else {}
        ids = sorted(set(hon) | set(dec), key=lambda i: emps.get(i, {}).get("nome", ""))
        cab = ["Empresa", "Honorário", "Pago", "Data pgto", "Situação"]
        larg = [46, 14, 14, 12, 16]
        if dec:
            cab += ["13º", "13º pago", "Data pgto 13º", "Situação 13º"]
            larg += [14, 14, 13, 16]
        cab += ["Falta"]
        larg += [14]
        linhas = []
        for i in ids:
            e = emps.get(i, {"nome": "?"})
            ln = [e["nome"]]
            falta = 0.0
            for grupo in ([hon] + ([dec] if dec else [])):
                l = grupo.get(i)
                if l:
                    datas = ", ".join(data_br(p["data"]) for p in l["pagos"] if p.get("data"))
                    ln += [float(l["valor"]), pago_de(l), datas, situacao_txt(l)]
                    falta += max(0.0, float(l["valor"]) - pago_de(l))
                else:
                    ln += ["", "", "", "-"]
            ln.append(round(falta, 2))
            linhas.append(ln)
        tot = [1, 2] + ([5, 6] if dec else []) + [len(cab) - 1]
        a, m = comp.split("-")
        nome = f"Honorarios {m}-{a} (gerada {agora}).xlsx"
        titulo = f"Honorários referente a {m}/{a}" + (f" e 13º {ano}" if dec else "") + f" — {d['config']['escritorio']}"
        if pdf:
            todos = list(hon.values()) + list(dec.values())
            total_v = sum(float(l["valor"]) for l in todos)
            recebido = sum(min(pago_de(l), float(l["valor"])) for l in todos)
            st = lambda x: x if x in ("-", "Não paga") else ("OK" if x == "Pago" else "Em atraso")
            def obs_de(i):
                txt = [str(g[i].get("obs") or "").strip() for g in (hon, dec) if g.get(i)]
                return " / ".join(t for t in txt if t)
            lin_p = [[ln[0], st(ln[4])] + ([st(ln[8])] if dec else []) + [ln[-1], obs_de(i)]
                     for i, ln in zip(ids, linhas)]
            ok_n = sum(1 for ln in lin_p if ln[-2] <= 0.005)
            resumo = [("Já recebido", f"R$ {brl(recebido)}", f"{ok_n} de {len(lin_p)} clientes em dia", "verde"),
                      ("Falta receber", f"R$ {brl(total_v - recebido)}", f"{len(lin_p) - ok_n} clientes em atraso", "vermelho"),
                      ("Total do mês", f"R$ {brl(total_v)}", f"honorário {m}/{a}" + (f" + 13º {ano}" if dec else ""), "")]
            return escrever_pdf(area_de_trabalho() / nome.replace(".xlsx", ".pdf"),
                                f"Honorários de {m}/{a}" + (f" e 13º {ano}" if dec else ""),
                                "Quem pagou e quanto falta por cliente",
                                ["Empresa", "Honorário"] + (["13º"] if dec else []) + ["Falta pagar", "Observação"],
                                lin_p, [len(lin_p[0]) - 2] if lin_p else [], None, resumo, "empresa", grande=True)
        escrever_xlsx(PLANILHAS / nome, titulo, cab, linhas, larg, tot)
    elif tipo == "abertos":
        cab = ["Empresa", "Contato", "WhatsApp", "Referente", "Vencimento", "Valor", "Pago", "Falta", "Dias de atraso"]
        linhas = []
        for l in sorted(d["lanc"], key=lambda l: (emps.get(l["emp"], {}).get("nome", ""), l["venc"])):
            f = float(l["valor"]) - pago_de(l)
            if f <= 0.005:
                continue
            e = emps.get(l["emp"], {})
            atraso = (dt.date.today() - dt.date.fromisoformat(l["venc"])).days
            linhas.append([e.get("nome", "?"), e.get("contato", ""), e.get("whatsapp", ""), comp_txt(l), data_br(l["venc"]),
                           float(l["valor"]), pago_de(l), round(f, 2), max(0, atraso)])
        nome = f"Em aberto (gerada {agora}).xlsx"
        if pdf:
            falta_t = sum(ln[7] for ln in linhas)
            n_emp = len({ln[0] for ln in linhas})
            atras = [ln for ln in linhas if ln[8] > 0]
            resumo = [("Total em aberto", f"R$ {brl(falta_t)}", f"{len(linhas)} cobrança(s)", "vermelho"),
                      ("Empresas devendo", str(n_emp), "com pelo menos um valor em aberto", "ouro"),
                      ("Já vencido", f"R$ {brl(sum(ln[7] for ln in atras))}", f"{len(atras)} cobrança(s) em atraso", "vermelho")]
            return escrever_pdf(area_de_trabalho() / nome.replace(".xlsx", ".pdf"), "Quem está devendo",
                                f"Honorários em aberto em {data_br(hoje())} · todos os meses",
                                [c for i, c in enumerate(cab) if i not in (6, 8)],
                                [[v for i, v in enumerate(ln) if i not in (6, 8)] for ln in linhas], [5, 6], None, resumo, "cobrança")
        escrever_xlsx(PLANILHAS / nome, f"Honorários em aberto em {data_br(hoje())} — {d['config']['escritorio']}",
                      cab, linhas, [46, 18, 15, 22, 12, 14, 14, 14, 10], [5, 6, 7])
    else:
        cab = ["Empresa", "Contato", "CNPJ/CPF", "WhatsApp", "E-mail", "Honorário mensal", "Situação"]
        linhas = [[e["nome"], e.get("contato", ""), e.get("cnpj", ""), e.get("whatsapp", ""), e.get("email", ""),
                   float(e["valor"]), "Ativa" if e["ativo"] else "Inativa"] for e in d["empresas"]]
        nome = f"Empresas (gerada {agora}).xlsx"
        if pdf:
            ativas = [ln for ln in linhas if ln[6] == "Ativa"]
            resumo = [("Empresas ativas", str(len(ativas)), f"de {len(linhas)} cadastradas", ""),
                      ("Honorário mensal (ativas)", f"R$ {brl(sum(ln[5] for ln in ativas))}", "soma dos valores mensais", "verde")]
            return escrever_pdf(area_de_trabalho() / nome.replace(".xlsx", ".pdf"), "Empresas e valores de honorário",
                                "Cadastro das empresas que pagam honorário", cab, linhas, [5], None, resumo)
        escrever_xlsx(PLANILHAS / nome, f"Empresas que pagam honorário — {d['config']['escritorio']}",
                      cab, linhas, [46, 18, 20, 15, 28, 16, 10], [5])
    return PLANILHAS / nome


# ----------------------------------------------------------------- acoes
def acao(nome, p):
    with trava:
        d = ler()
        emps = {e["id"]: e for e in d["empresas"]}
        lanc = {l["id"]: l for l in d["lanc"]}
        cfg = d["config"]

        if nome == "empresa":
            e = p.get("empresa") or {}
            nomee = re.sub(r"\s+", " ", str(e.get("nome") or "")).strip().upper()
            if not nomee:
                return {"ok": False, "msg": "Informe o nome da empresa."}
            try:
                valor = round(float(e.get("valor") or 0), 2)
            except ValueError:
                return {"ok": False, "msg": "Valor do honorário inválido."}
            campos = {"nome": nomee, "contato": str(e.get("contato") or "").strip(),
                      "cnpj": str(e.get("cnpj") or "").strip(), "whatsapp": re.sub(r"\D", "", str(e.get("whatsapp") or "")),
                      "email": str(e.get("email") or "").strip(), "valor": valor, "ativo": bool(e.get("ativo", True)),
                      "obs": str(e.get("obs") or "").strip(),
                      "grupo": re.sub(r"\s+", " ", str(e.get("grupo") or "")).strip() or d["grupos"][0]}
            if campos["grupo"] not in d["grupos"]:
                d["grupos"].append(campos["grupo"])
            msg = "Empresa salva."
            if e.get("id") in emps:
                antes = emps[e["id"]]["valor"]
                emps[e["id"]].update(campos)
                if abs(antes - valor) > 0.005:
                    # o novo valor vale tambem para o que ainda nao foi pago (folha do mes e 13o em aberto)
                    n = 0
                    for l in d["lanc"]:
                        if l["emp"] == e["id"] and not l["pagos"] and abs(float(l["valor"]) - antes) < 0.005:
                            l["valor"] = valor
                            n += 1
                    msg = f"Valor alterado para R$ {brl(valor)}" + (f" (também em {n} lançamento(s) ainda não pago(s))." if n else ".")
            else:
                d["empresas"].append(dict(campos, id=novo_id()))
            d["empresas"].sort(key=lambda x: ordem(x["nome"]))
            gravar(d)
            return {"ok": True, "msg": msg}

        elif nome == "grupo_novo":
            g = re.sub(r"\s+", " ", str(p.get("nome") or "")).strip()
            if not g:
                return {"ok": False, "msg": "Informe o nome do grupo."}
            if g.lower() in [x.lower() for x in d["grupos"]]:
                return {"ok": False, "msg": "Já existe um grupo com esse nome."}
            d["grupos"].append(g)
            gravar(d)
            return {"ok": True, "msg": f"Grupo {g} criado.", "grupo": g}

        elif nome == "grupo_renomear":
            de, para = str(p.get("de") or ""), re.sub(r"\s+", " ", str(p.get("para") or "")).strip()
            if de not in d["grupos"] or not para:
                return {"ok": False, "msg": "Grupo inválido."}
            if para.lower() != de.lower() and para.lower() in [x.lower() for x in d["grupos"]]:
                return {"ok": False, "msg": "Já existe um grupo com esse nome."}
            d["grupos"] = [para if x == de else x for x in d["grupos"]]
            for e in d["empresas"]:
                if e.get("grupo") == de:
                    e["grupo"] = para
            gravar(d)
            return {"ok": True, "msg": f"Grupo renomeado para {para}.", "grupo": para}

        elif nome == "excluir_empresa":
            eid = p.get("id")
            if any(l["emp"] == eid and l["pagos"] for l in d["lanc"]):
                return {"ok": False, "msg": "Esta empresa tem pagamentos registrados. Marque como inativa em vez de excluir."}
            d["empresas"] = [e for e in d["empresas"] if e["id"] != eid]
            d["lanc"] = [l for l in d["lanc"] if l["emp"] != eid]

        elif nome == "gerar_mes":
            comp = str(p.get("comp") or "")
            if not re.fullmatch(r"\d{4}-\d{2}", comp):
                return {"ok": False, "msg": "Competência inválida."}
            ja = {l["emp"] for l in d["lanc"] if l["tipo"] == "hon" and l["comp"] == comp}
            n = 0
            g = p.get("grupo")
            for e in d["empresas"]:
                if g and e.get("grupo") != g:
                    continue
                if e["ativo"] and e["id"] not in ja and e["valor"] > 0:
                    d["lanc"].append({"id": novo_id(), "emp": e["id"], "tipo": "hon", "comp": comp, "valor": e["valor"],
                                      "venc": venc_padrao(comp, cfg["dia_venc"]), "pagos": [], "obs": ""})
                    n += 1
            gravar(d)
            return {"ok": True, "msg": f"{n} honorário(s) lançados para {comp[5:]}/{comp[:4]}." if n else
                    "Todas as empresas ativas já têm o honorário desta competência."}

        elif nome == "gerar_13":
            ano = int(p.get("ano") or dt.date.today().year)
            comp = f"{ano}-12"
            ja = {l["emp"] for l in d["lanc"] if l["tipo"] == "13" and l["comp"] == comp}
            n = 0
            g = p.get("grupo")
            for e in d["empresas"]:
                if g and e.get("grupo") != g:
                    continue
                if e["ativo"] and e["id"] not in ja and e["valor"] > 0:
                    d["lanc"].append({"id": novo_id(), "emp": e["id"], "tipo": "13", "comp": comp, "valor": e["valor"],
                                      "venc": f"{ano}-12-{int(cfg['dia_venc_13']):02d}", "pagos": [], "obs": ""})
                    n += 1
            gravar(d)
            return {"ok": True, "msg": f"13º de {ano} lançado para {n} empresa(s)." if n else f"O 13º de {ano} já estava lançado."}

        elif nome == "lancar_avulso":
            eid = p.get("emp")
            if eid not in emps:
                return {"ok": False, "msg": "Escolha a empresa."}
            comp = str(p.get("comp") or "")
            tipo = "13" if p.get("tipo") == "13" else "hon"
            if not re.fullmatch(r"\d{4}-\d{2}", comp):
                return {"ok": False, "msg": "Competência inválida."}
            if any(l["emp"] == eid and l["tipo"] == tipo and l["comp"] == comp for l in d["lanc"]):
                return {"ok": False, "msg": "Esta empresa já tem esse lançamento."}
            v = round(float(p.get("valor") or emps[eid]["valor"]), 2)
            d["lanc"].append({"id": novo_id(), "emp": eid, "tipo": tipo, "comp": comp, "valor": v,
                              "venc": p.get("venc") or (venc_padrao(comp, cfg["dia_venc"]) if tipo == "hon"
                                                         else f"{comp[:4]}-12-{int(cfg['dia_venc_13']):02d}"),
                              "pagos": [], "obs": ""})

        elif nome == "editar_lanc":
            l = lanc.get(p.get("id"))
            if not l:
                return {"ok": False, "msg": "Lançamento não encontrado."}
            if "valor" in p:
                try:
                    v = round(float(p["valor"]), 2)
                except (TypeError, ValueError):
                    return {"ok": False, "msg": "Valor inválido."}
                if v < 0:
                    return {"ok": False, "msg": "O valor não pode ser negativo."}
                l["valor"] = v
                if p.get("cadastro") and l["emp"] in emps:      # usar nos proximos meses tambem
                    emps[l["emp"]]["valor"] = v
            if p.get("venc"):
                l["venc"] = p["venc"]
            if "obs" in p:
                l["obs"] = str(p["obs"] or "").strip()

        elif nome == "excluir_lanc":
            l = lanc.get(p.get("id"))
            if l and l["pagos"]:
                return {"ok": False, "msg": "Desfaça os pagamentos antes de excluir o lançamento."}
            d["lanc"] = [x for x in d["lanc"] if x["id"] != p.get("id")]

        elif nome == "pagar":
            l = lanc.get(p.get("id"))
            if not l:
                return {"ok": False, "msg": "Lançamento não encontrado."}
            try:
                v = round(float(p.get("valor")), 2)
            except (TypeError, ValueError):
                return {"ok": False, "msg": "Valor inválido."}
            if v <= 0:
                return {"ok": False, "msg": "Valor precisa ser maior que zero."}
            falta = round(float(l["valor"]) - pago_de(l), 2)
            if v > falta + 0.005 and not p.get("acima"):
                return {"ok": False, "msg": f"O valor passa do que falta (R$ {brl(falta)}).", "confirmar_acima": True}
            data = p.get("data") or hoje()
            l["pagos"].append({"data": data, "valor": v, "forma": str(p.get("forma") or "").strip(), "recibo": None})
            idx = len(l["pagos"]) - 1
            resp = {"ok": True, "msg": "Pagamento registrado."}
            if p.get("recibo"):
                arq, num = gerar_recibo(d, l, idx)
                resp.update(msg=f"Pagamento registrado. Recibo nº {num} gerado.", arquivo=str(arq))
                gravar(d)
                abrir(arq)
                return resp
            gravar(d)
            return resp

        elif nome == "marcar":
            # um clique: pago o que falta, hoje, na forma padrao
            l = lanc.get(p.get("id"))
            if not l:
                return {"ok": False, "msg": "Lançamento não encontrado."}
            f = round(float(l["valor"]) - pago_de(l), 2)
            if f <= 0:
                return {"ok": True}
            l["pagos"].append({"data": hoje(), "valor": f, "forma": cfg.get("forma_padrao") or "PIX", "recibo": None})

        elif nome == "desmarcar":
            l = lanc.get(p.get("id"))
            if not l:
                return {"ok": False, "msg": "Lançamento não encontrado."}
            l["pagos"] = []

        elif nome == "desmarcar_todos":
            # tira o OK de todos os pagamentos da folha que esta na tela (honorario do mes + 13o)
            ids = set(p.get("ids") or [])
            alvos = [l for l in d["lanc"] if l["id"] in ids and l["pagos"]]
            if not alvos:
                return {"ok": False, "msg": "Nenhum pagamento marcado nesta folha."}
            try:                                   # copia antes de apagar, para poder voltar atras
                bk = DADOS / "backup"
                bk.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ARQ, bk / f"antes_desmarcar_{dt.datetime.now():%Y%m%d_%H%M%S}.json")
            except Exception:
                pass
            for l in alvos:
                l["pagos"] = []
            gravar(d)
            return {"ok": True, "msg": f"OK tirado de {len(alvos)} pagamento(s). "
                                       "Uma cópia de antes ficou na pasta backup."}

        elif nome == "planilha":
            g = p.get("grupo") or ""
            dg = d
            if g:
                ids_g = {e["id"] for e in d["empresas"] if e.get("grupo") == g}
                dg = dict(d, empresas=[e for e in d["empresas"] if e["id"] in ids_g],
                          lanc=[l for l in d["lanc"] if l["emp"] in ids_g])
            _GRUPO["v"] = g
            if p.get("formato") == "html":
                _SO_HTML["v"] = True
                try:
                    arq = gerar_planilha(dg, p.get("tipo") or "mes", str(p.get("comp") or ""), "pdf")
                finally:
                    _GRUPO["v"] = ""
                    _SO_HTML["v"] = False
                return {"ok": True, "html": arq.read_text(encoding="utf-8")}
            try:
                arq = gerar_planilha(dg, p.get("tipo") or "mes", str(p.get("comp") or ""), p.get("formato") or "xlsx")
            finally:
                _GRUPO["v"] = ""
            if g and arq.exists():
                novo = arq.with_name(re.sub(r'[\\/:*?"<>|]', "", g) + " - " + arq.name)
                try:
                    arq.replace(novo)
                    arq = novo
                except OSError:
                    pass
            abrir(arq)
            return {"ok": True, "msg": f"{'PDF salvo na Área de Trabalho' if arq.suffix == '.pdf' else 'Planilha gerada'}: {arq.name}{'' if arq.suffix == '.pdf' else ' (pasta Planilhas)'}.", "arquivo": str(arq)}

        elif nome == "desfazer":
            l = lanc.get(p.get("id"))
            i = int(p.get("idx", -1))
            if not l or not (0 <= i < len(l["pagos"])):
                return {"ok": False, "msg": "Pagamento não encontrado."}
            l["pagos"].pop(i)

        elif nome == "recibo":
            l = lanc.get(p.get("id"))
            i = int(p.get("idx", -1))
            if not l or not (0 <= i < len(l["pagos"])):
                return {"ok": False, "msg": "Pagamento não encontrado."}
            arq, num = gerar_recibo(d, l, i)
            gravar(d)
            abrir(arq)
            return {"ok": True, "msg": f"Recibo nº {num} aberto.", "arquivo": str(arq)}

        elif nome == "reajuste":
            ids = set(p.get("ids") or [])
            try:
                pct = float(str(p.get("pct")).replace(",", "."))
            except ValueError:
                return {"ok": False, "msg": "Percentual inválido."}
            desde = str(p.get("desde") or "")
            if not ids or not re.fullmatch(r"\d{4}-\d{2}", desde):
                return {"ok": False, "msg": "Escolha as empresas e a competência inicial."}
            n = 0
            for e in d["empresas"]:
                if e["id"] in ids:
                    antes = e["valor"]
                    e["valor"] = round(antes * (1 + pct / 100), 2)
                    if p.get("arredondar"):
                        e["valor"] = float(round(e["valor"]))
                    d["reajustes"].append({"data": hoje(), "emp": e["id"], "nome": e["nome"], "de": antes,
                                           "para": e["valor"], "pct": pct, "desde": desde})
                    for l in d["lanc"]:          # lancamentos ainda sem pagamento a partir da competencia
                        if l["emp"] == e["id"] and l["tipo"] == "hon" and l["comp"] >= desde and not l["pagos"]:
                            l["valor"] = e["valor"]
                    n += 1
            gravar(d)
            return {"ok": True, "msg": f"Reajuste de {brl(pct)}% aplicado em {n} empresa(s)."}

        elif nome == "config":
            c = p.get("config") or {}
            for k in CFG_PADRAO:
                if k in c:
                    cfg[k] = c[k]
            cfg["dia_venc"] = max(1, min(int(cfg.get("dia_venc") or 10), 28))
            cfg["dia_venc_13"] = max(1, min(int(cfg.get("dia_venc_13") or 20), 31))

        elif nome == "cobrar":
            e = emps.get(p.get("emp"))
            if not e:
                return {"ok": False, "msg": "Empresa não encontrada."}
            abertos = [l for l in d["lanc"] if l["emp"] == e["id"] and pago_de(l) < float(l["valor"]) - 0.005]
            if not abertos:
                return {"ok": False, "msg": "Esta empresa não tem nada em aberto."}
            itens = "; ".join(f"{comp_txt(l)} (venc. {data_br(l['venc'])}) R$ {brl(float(l['valor']) - pago_de(l))}"
                              for l in sorted(abertos, key=lambda x: x["venc"]))
            total = sum(float(l["valor"]) - pago_de(l) for l in abertos)
            msg = cfg["msg_cobranca"].format(contato=(" " + e["contato"]) if e.get("contato") else "",
                                             escritorio=cfg["escritorio"], itens=itens, total=brl(total),
                                             pix=(f" Chave PIX: {cfg['pix']}." if cfg.get("pix") else ""))
            canal = p.get("canal")
            if canal == "whatsapp":
                num = e.get("whatsapp") or ""
                if num and not num.startswith("55"):
                    num = "55" + num
                url = (f"https://wa.me/{num}?text=" if num else "https://wa.me/?text=") + urllib.parse.quote(msg)
                abrir(url)
            elif canal == "email":
                assunto = f"Honorários em aberto - {cfg['escritorio']}"
                url = f"mailto:{e.get('email') or ''}?subject={urllib.parse.quote(assunto)}&body={urllib.parse.quote(msg)}"
                abrir(url)
            return {"ok": True, "msg": "Mensagem pronta: confira e envie." if canal else "Mensagem copiada.", "texto": msg}

        else:
            return {"ok": False, "msg": "ação desconhecida"}
        gravar(d)
        return {"ok": True}


# ----------------------------------------------------------------- servidor
ultimo_ping = time.time()
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, o, code=200):
        b = json.dumps(o, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        global ultimo_ping
        u = urlparse(self.path)
        if u.path == "/api/dados":
            ultimo_ping = time.time()
            with trava:
                d = ler()
            return self._json(dict(d, versao=VERSAO, hoje=hoje()))
        rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
        arq = (UI / rel).resolve()
        if UI.resolve() in arq.parents and arq.is_file():
            b = arq.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(arq.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)
        else:
            self.send_error(404)

    def do_POST(self):
        global ultimo_ping
        u = urlparse(self.path)
        if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{PORTA}", f"http://localhost:{PORTA}"):
            return self._json({"ok": False}, 403)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            p = json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}
        except Exception:
            return self._json({"ok": False, "msg": "Requisição inválida"}, 400)
        if u.path == "/api/ping":
            ultimo_ping = time.time()
            return self._json({"ok": True})
        if u.path == "/api/sair":                     # uma versao nova do programa pediu o lugar
            self._json({"ok": True})
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return
        if u.path in ("/api/abrir_recibos", "/api/abrir_planilhas"):
            pasta = RECIBOS if "recibos" in u.path else PLANILHAS
            pasta.mkdir(parents=True, exist_ok=True)
            abrir(pasta)
            return self._json({"ok": True})
        if u.path.startswith("/api/"):
            try:
                return self._json(acao(u.path[5:], p))
            except Exception as e:
                return self._json({"ok": False, "msg": f"Erro: {e}"})
        return self._json({"ok": False}, 404)


def abrir_janela():
    url = f"http://127.0.0.1:{PORTA}/"
    perfil = DADOS / "perfil_janela"
    for exe in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={perfil}", "--window-size=1320,880",
                              "--no-first-run", "--no-default-browser-check"])
            return
    webbrowser.open(url)


def vigia():
    while True:
        time.sleep(10)
        if time.time() - ultimo_ping > 90:
            os._exit(0)


def versao_rodando():
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORTA}/api/dados", timeout=3) as r:
            return json.loads(r.read().decode("utf-8")).get("versao")
    except Exception:
        return None


def porta_livre():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORTA)) != 0


def tirar_versao_antiga():
    import urllib.request
    try:
        rq = urllib.request.Request(f"http://127.0.0.1:{PORTA}/api/sair", data=b"{}", method="POST",
                                    headers={"Content-Type": "application/json"})
        urllib.request.urlopen(rq, timeout=3).read()
    except Exception:
        pass
    for _ in range(20):
        if porta_livre():
            return
        time.sleep(0.3)
    if os.name == "nt":                      # versao antiga sem /api/sair: encerra pelo numero do processo
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True,
                                 creationflags=0x08000000).stdout
            pids = {l.split()[-1] for l in out.splitlines()
                    if f"127.0.0.1:{PORTA} " in l and ("LISTEN" in l.upper() or "ESCUTANDO" in l.upper())}
            for pid in pids:
                if pid.isdigit() and int(pid) != os.getpid():
                    subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, creationflags=0x08000000)
        except Exception:
            pass
    for _ in range(30):
        if porta_livre():
            return
        time.sleep(0.3)


def main():
    sem_janela = "--sem-janela" in sys.argv
    with socket.socket() as s:
        s.settimeout(0.5)
        ocupada = s.connect_ex(("127.0.0.1", PORTA)) == 0
    if ocupada:
        if versao_rodando() == VERSAO:
            if not sem_janela:
                abrir_janela()
            return
        tirar_versao_antiga()                # programa atualizado: fecha o antigo e abre o novo
    DADOS.mkdir(parents=True, exist_ok=True)
    with trava:
        ler()                       # cria a carga inicial na primeira vez
    srv = ThreadingHTTPServer(("127.0.0.1", PORTA), H)
    if not sem_janela:
        threading.Thread(target=vigia, daemon=True).start()
        threading.Timer(0.6, abrir_janela).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
