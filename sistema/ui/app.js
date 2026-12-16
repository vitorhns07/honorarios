"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const brl = v => Number(v || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const lerValor = t => { const x = String(t ?? "").replace(/[^\d,.-]/g, ""); if (!x) return NaN;
  return Number(/,\d{1,2}$/.test(x) ? x.replace(/\./g, "").replace(",", ".") : x.replace(/,/g, "")); };
const dataBr = iso => iso ? iso.split("-").reverse().join("/") : "—";
const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
const compTxt = c => `${MESES[+c.slice(5) - 1]} de ${c.slice(0, 4)}`;
const compTitulo = c => compTxt(c).replace(/^./, x => x.toUpperCase());
const norm = t => String(t || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
async function post(acao, dados) {
  const r = await fetch("/api/" + acao, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(dados || {}) }).then(r => r.json());
  if (r.msg) toast(r.msg);
  if (r.ok !== false) await carregar();
  return r;
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.classList.add("ver"); clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("ver"), 3500); }

let D = { empresas: [], lanc: [], config: {}, reajustes: [] };
let emp = {}, hojeIso = "";
let comp = "";
let GRUPOS = ["Brasil Beach"];
let grupo = (() => { try { return localStorage.getItem("hon_grupo") || ""; } catch (e) { return ""; } })();
function desenharGrupos() {
  const sel = $("#grupoSel");
  sel.innerHTML = GRUPOS.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join("") +
    `<option value="__novo">+ Novo grupo…</option><option value="__renomear">Renomear este grupo…</option>`;
  sel.value = grupo;
  $("#emGrupo").innerHTML = GRUPOS.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join("");
}
$("#grupoSel").addEventListener("change", async e => {
  const v = e.target.value;
  if (v === "__novo") {
    const nome = (prompt("Nome do novo grupo de clientes:") || "").trim();
    if (nome) { const r = await post("grupo_novo", { nome }); if (r.ok !== false) { grupo = r.grupo; await carregar(); return; } }
    e.target.value = grupo; return;
  }
  if (v === "__renomear") {
    const para = (prompt(`Novo nome para o grupo "${grupo}":`, grupo) || "").trim();
    if (para && para !== grupo) { const r = await post("grupo_renomear", { de: grupo, para }); if (r.ok !== false) { grupo = r.grupo; await carregar(); return; } }
    e.target.value = grupo; return;
  }
  grupo = v; comp = ""; await carregar();
});

const pago = l => l.pagos.reduce((a, p) => a + Number(p.valor || 0), 0);
const falta = l => Math.max(0, Math.round((Number(l.valor) - pago(l)) * 100) / 100);
function situacao(l) {
  if (falta(l) < 0.005) return "pago";
  if (l.venc < hojeIso) return "atrasado";
  return pago(l) > 0 ? "parcial" : "aberto";
}
const SIT = { pago: ["ok", "Pago"], parcial: ["parcial", "Parcial"], aberto: ["aberto", "Em aberto"], atrasado: ["atraso", "Atrasado"] };
const refTxt = l => l.tipo === "13" ? `13º ${l.comp.slice(0, 4)}` : `${l.comp.slice(5)}/${l.comp.slice(0, 4)}`;
const diasAtraso = l => Math.floor((new Date(hojeIso) - new Date(l.venc)) / 864e5);

/* ---------- abas ---------- */
$$(".aba").forEach(b => b.addEventListener("click", () => {
  $$(".aba").forEach(x => x.classList.toggle("ativa", x === b));
  $$(".painel").forEach(p => p.hidden = p.id !== "aba-" + b.dataset.aba);
  desenhar();
}));

/* ---------- carregar ---------- */
async function carregar() {
  const tudo = await fetch("/api/dados").then(r => r.json());
  GRUPOS = tudo.grupos?.length ? tudo.grupos : ["Brasil Beach"];
  if (!GRUPOS.includes(grupo)) grupo = GRUPOS[0];
  try { localStorage.setItem("hon_grupo", grupo); } catch (e) {}
  // a tela mostra so as empresas do grupo escolhido
  const doGrupo = new Set(tudo.empresas.filter(e => (e.grupo || GRUPOS[0]) === grupo).map(e => e.id));
  D = Object.assign(tudo, { empresas: tudo.empresas.filter(e => doGrupo.has(e.id)), lanc: tudo.lanc.filter(l => doGrupo.has(l.emp)) });
  desenharGrupos();
  emp = Object.fromEntries(D.empresas.map(e => [e.id, e]));
  hojeIso = D.hoje;
  if (!comp) {
    const comps = D.lanc.filter(l => l.tipo === "hon").map(l => l.comp).sort();
    comp = comps[comps.length - 1] || hojeIso.slice(0, 7);
  }
  $("#sub").textContent = D.config.escritorio || "";
  desenhar();
}

/* ---------- FOLHA DO MES ---------- */
function mudarMes(delta) {
  let [a, m] = comp.split("-").map(Number); m += delta;
  if (m < 1) { m = 12; a--; } if (m > 12) { m = 1; a++; }
  comp = `${a}-${String(m).padStart(2, "0")}`; desenhar();
}
$("#mesAnt").addEventListener("click", () => mudarMes(-1));
$("#mesProx").addEventListener("click", () => mudarMes(1));
$("#busca").addEventListener("input", desenhar);
$("#soFalta").addEventListener("change", desenhar);

function botaoPg(l) {
  if (!l) return `<span class="sem">—</span>`;
  const s = situacao(l);
  const valor = `<button class="v" data-valor="${l.id}" title="Clique para mudar o valor">${brl(l.valor)}</button>`;
  if (Number(l.valor) < 0.005) return `${valor}<span class="pg isento" title="Valor zerado: não paga">Não paga</span>`;
  if (s === "pago") return `${valor}<button class="pg ok" data-desmarcar="${l.id}" title="Clique para desfazer">✓ OK</button>`;
  if (pago(l) > 0) return `${valor}<button class="pg parcial" data-ver="${l.id}" title="Pagou parte: clique para ver">falta ${brl(falta(l))}</button>`;
  return `${valor}<button class="pg ${s === "atrasado" ? "atraso" : ""}" data-marcar="${l.id}">Marcar OK</button>`;
}
function desenharMes() {
  $("#mesTxt").textContent = compTitulo(comp);
  const ano = comp.slice(0, 4), mostra13 = comp.slice(5) === "11";
  const hon = Object.fromEntries(D.lanc.filter(l => l.tipo === "hon" && l.comp === comp).map(l => [l.emp, l]));
  const dec = mostra13 ? Object.fromEntries(D.lanc.filter(l => l.tipo === "13" && l.comp.slice(0, 4) === ano).map(l => [l.emp, l])) : {};
  const tem13 = Object.keys(dec).length > 0;
  $$(".col13").forEach(c => c.hidden = !tem13);
  $("#tabMes thead .col13").textContent = `13º ${ano}`;
  const todos = [...Object.values(hon), ...Object.values(dec)];
  const soma = (ls, f) => ls.reduce((a, l) => a + f(l), 0);
  const abertos = todos.filter(l => falta(l) > 0.005);
  $("#cPrev").textContent = brl(soma(todos, l => Number(l.valor))); $("#cPrevN").textContent = `${Object.keys(hon).length} empresa(s)` + (tem13 ? " · com 13º" : "");
  $("#cRec").textContent = brl(soma(todos, pago)); const okDe = ls => ls.filter(l => situacao(l) === "pago").length;
  $("#cRecN").textContent = tem13
    ? `Honorário: ${okDe(Object.values(hon))} de ${Object.keys(hon).length} pagaram · 13º: ${okDe(Object.values(dec))} de ${Object.keys(dec).length}`
    : `${okDe(Object.values(hon))} de ${Object.keys(hon).length} pagaram`;
  $("#cAb").textContent = brl(soma(abertos, falta)); $("#cAbN").textContent = `${new Set(abertos.map(l => l.emp)).size} empresa(s) devendo`;
  const faltam = D.empresas.filter(e => e.ativo && e.valor > 0 && !hon[e.id]);
  $("#avisoGerar").hidden = !faltam.length;
  $("#avisoGerarTxt").textContent = Object.keys(hon).length ? `${faltam.length} empresa(s) ativa(s) ainda não estão nesta folha.`
    : `A folha de ${compTxt(comp)} ainda não foi criada. Clique em "Lançar o mês" para colocar as ${faltam.length} empresas ativas.`;
  const q = norm($("#busca").value), so = $("#soFalta").checked;
  const ids = [...new Set([...Object.keys(hon), ...Object.keys(dec)])]
    .filter(id => !q || norm(emp[id]?.nome + " " + emp[id]?.contato).includes(q))
    .filter(id => !so || [hon[id], dec[id]].some(l => l && falta(l) > 0.005))
    .sort((a, b) => norm(emp[a]?.nome).localeCompare(norm(emp[b]?.nome)));
  $("#tabMes tbody").innerHTML = ids.map(id => {
    const h = hon[id], d = dec[id], f = (h ? falta(h) : 0) + (d ? falta(d) : 0);
    const alvo = h || d, obsTxt = alvo?.obs || "";
    const obs = h && d?.obs ? `13º: ${d.obs}` : "";
    return `<tr class="${f < 0.005 ? "ok" : ""}">
      <td><button class="nome" data-emp="${id}" title="Detalhes, pagamento parcial e recibo">${esc(emp[id]?.nome)}</button>${obs ? `<span class="sub">${esc(obs)}</span>` : ""}</td>
      <td class="num celpg">${botaoPg(h)}</td>
      <td class="num celpg col13" ${tem13 ? "" : "hidden"}>${botaoPg(d)}</td>
      <td class="num">${f > 0.005 ? `<b>${brl(f)}</b>` : `<span class="sem">—</span>`}</td>
      <td class="col-obs">${alvo ? `<input class="obs-in" data-obs="${alvo.id}" value="${esc(obsTxt)}" maxlength="150" placeholder="Escrever…" title="Observação (salva sozinha ao sair do campo)">` : ""}</td></tr>`;
  }).join("");
  const hs = Object.values(hon), ds = Object.values(dec);
  $("#tHon").innerHTML = `${brl(soma(hs, l => +l.valor))}<span class="sub">recebido ${brl(soma(hs, pago))}</span>`;
  $("#t13").innerHTML = `${brl(soma(ds, l => +l.valor))}<span class="sub">recebido ${brl(soma(ds, pago))}</span>`;
  $("#tFalta").textContent = brl(soma(abertos, falta));
  $("#mesVazio").hidden = !!ids.length;
  $("#mesVazio").textContent = Object.keys(hon).length ? "Nada com esse filtro." : `Folha de ${compTxt(comp)} ainda vazia.`;
}
$("#btnGerar").addEventListener("click", async () => {
  if (confirm(`Criar a folha de ${compTxt(comp)} com as empresas ativas do grupo ${grupo}?\n(Vencimento: dia ${D.config.dia_venc} do mês seguinte.)`)) await post("gerar_mes", { comp, grupo });
});
$("#btn13").addEventListener("click", async () => {
  const ano = comp.slice(0, 4);
  if (confirm(`Lançar o 13º de ${ano} (valor = honorário mensal) para as empresas ativas do grupo ${grupo} que ainda não têm?\nEle aparece na folha de novembro.`)) await post("gerar_13", { ano, grupo });
});
$("#btnPastaRecibos").addEventListener("click", () => post("abrir_recibos"));
$("#btnDesmarcarTodos").addEventListener("click", async () => {
  // o que esta nesta folha: honorario do mes + 13o do ano (o 13o aparece so em novembro)
  const ano = comp.slice(0, 4), mostra13 = comp.slice(5) === "11";
  const ls = D.lanc.filter(l => ((l.tipo === "hon" && l.comp === comp) || (mostra13 && l.tipo === "13" && l.comp.slice(0, 4) === ano))
    && (l.pagos || []).length);
  if (!ls.length) { toast("Nenhum pagamento marcado nesta folha."); return; }
  const tot = ls.reduce((a, l) => a + pago(l), 0);
  if (!confirm(`Desmarcar TODOS os pagamentos da folha de ${compTxt(comp)}${mostra13 ? " (e do 13º " + ano + ")" : ""}?\n\n` +
               `${ls.length} pagamento(s), R$ ${brl(tot)} voltam para "falta pagar".\n` +
               `Recibos já gerados não são apagados. Uma cópia de antes fica na pasta backup.`)) return;
  await post("desmarcar_todos", { ids: ls.map(l => l.id) });
});
$("#tabMes").addEventListener("click", async e => {
  const m = e.target.closest("[data-marcar]"); if (m) return post("marcar", { id: m.dataset.marcar });
  const vl = e.target.closest("[data-valor]");
  if (vl) {
    const l = D.lanc.find(x => x.id === vl.dataset.valor); if (!l) return;
    const nome = emp[l.emp]?.nome || "";
    const txt = prompt(`${nome}\n${l.tipo === "13" ? "13º " + l.comp.slice(0, 4) : "Honorário " + refTxt(l)}\n\nNovo valor (R$):`, brl(l.valor));
    if (txt === null) return;
    const v = lerValor(txt);
    if (!(v >= 0)) { toast("Valor inválido."); return; }
    const cad = l.tipo === "hon" && Math.abs(v - (emp[l.emp]?.valor || 0)) > 0.005 &&
      confirm(`Usar R$ ${brl(v)} também nos próximos meses (mudar no cadastro da empresa)?\nOK = sim · Cancelar = só neste mês`);
    await post("editar_lanc", { id: l.id, valor: v, cadastro: cad });
    toast(`Valor alterado para R$ ${brl(v)}` + (cad ? " (também nos próximos meses)." : " neste mês."));
    return;
  }
  const d = e.target.closest("[data-desmarcar]");
  if (d) { if (confirm("Desfazer o OK deste pagamento?")) await post("desmarcar", { id: d.dataset.desmarcar }); return; }
  const v = e.target.closest("[data-ver]"); if (v) return abrirLanc(v.dataset.ver);
  const n = e.target.closest("[data-emp]");
  if (n) { const ls = D.lanc.filter(l => l.emp === n.dataset.emp && ((l.tipo === "hon" && l.comp === comp) || (l.tipo === "13" && l.comp.slice(0, 4) === comp.slice(0, 4))));
    const alvo = ls.find(l => falta(l) > 0.005) || ls[0]; if (alvo) abrirLanc(alvo.id); }
});

/* planilha */
$("#btnPlanilha").addEventListener("click", e => { e.stopPropagation(); $("#menuPlan").hidden = !$("#menuPlan").hidden; });
document.addEventListener("click", () => { $("#menuPlan").hidden = true; });
document.addEventListener("click", async e => {
  if (e.target.closest("[data-imprimir]")) { $("#menuPlan").hidden = true; return imprimirPlanilha(); }
  const b = e.target.closest("[data-plan]"); if (!b) return;
  $("#menuPlan").hidden = true;
  if (b.dataset.plan === "pasta") return post("abrir_planilhas");
  const fmt = b.dataset.fmt || "xlsx";
  toast(fmt === "pdf" ? "Gerando o PDF…" : "Gerando a planilha…");
  await post("planilha", { tipo: b.dataset.plan, comp, formato: fmt, grupo });
});

/* pagar */
let pagando = null;
function abrirPagar(id) {
  const l = D.lanc.find(x => x.id === id); if (!l) return;
  pagando = l;
  $("#pgInfo").textContent = `${emp[l.emp].nome} · ${l.tipo === "13" ? "13º " + l.comp.slice(0, 4) : "honorário " + refTxt(l)} · falta R$ ${brl(falta(l))}`;
  $("#pgValor").value = brl(falta(l)); $("#pgData").value = hojeIso; $("#pgForma").value = D.config.forma_padrao || "PIX";
  $("#dlgPagar").showModal(); $("#pgValor").select();
}
$("#dlgPagar").addEventListener("close", async () => {
  if ($("#dlgPagar").returnValue !== "ok" || !pagando) return;
  const dados = { id: pagando.id, valor: lerValor($("#pgValor").value), data: $("#pgData").value, forma: $("#pgForma").value, recibo: $("#pgRecibo").checked };
  let r = await post("pagar", dados);
  if (r.confirmar_acima && confirm(r.msg + "\nRegistrar mesmo assim?")) r = await post("pagar", { ...dados, acima: true });
});

/* detalhes do lancamento */
let vendo = null;
function abrirLanc(id) {
  const l = D.lanc.find(x => x.id === id); if (!l) return;
  vendo = l;
  $("#lcTitulo").textContent = `${emp[l.emp].nome} · ${l.tipo === "13" ? "13º " + l.comp.slice(0, 4) : "honorário " + refTxt(l)}`;
  $("#lcValor").value = brl(l.valor); $("#lcVenc").value = l.venc; $("#lcObs").value = l.obs || "";
  $("#lcPagos").innerHTML = l.pagos.length ? `<table class="tabela mini-tab"><thead><tr><th>Data</th><th>Forma</th><th class="num">Valor</th><th></th></tr></thead><tbody>` +
    l.pagos.map((p, i) => `<tr><td>${p.data ? dataBr(p.data) : "—"}</td><td>${esc(p.forma || "")}</td><td class="num">${brl(p.valor)}</td>
      <td class="acoes"><button type="button" class="btn-link" data-recibo="${i}">${p.recibo ? "Recibo " + p.recibo : "Gerar recibo"}</button>
      <button type="button" class="btn-link perigo" data-desfazer="${i}">Desfazer</button></td></tr>`).join("") + "</tbody></table>"
    : `<p class="dica">Nenhum pagamento registrado.</p>`;
  $("#lcExcluir").hidden = !!l.pagos.length;
  $("#lcFalta").textContent = falta(l) > 0.005 ? `Falta R$ ${brl(falta(l))} de R$ ${brl(l.valor)}.` : "Pago.";
  $("#lcReceber").hidden = falta(l) < 0.005;
  $("#dlgLanc").showModal();
}
$("#lcReceber").addEventListener("click", () => { const id = vendo.id; $("#dlgLanc").close(); vendo = null; abrirPagar(id); });
$("#lcPagos").addEventListener("click", async e => {
  const r = e.target.closest("[data-recibo]");
  if (r) { await post("recibo", { id: vendo.id, idx: +r.dataset.recibo }); abrirLanc(vendo.id); return; }
  const d = e.target.closest("[data-desfazer]");
  if (d && confirm("Desfazer este pagamento?")) { $("#dlgLanc").close(); await post("desfazer", { id: vendo.id, idx: +d.dataset.desfazer }); }
});
$("#dlgLanc").addEventListener("close", async () => {
  const rv = $("#dlgLanc").returnValue; if (!vendo) return;
  if (rv === "ok") await post("editar_lanc", { id: vendo.id, valor: lerValor($("#lcValor").value), venc: $("#lcVenc").value, obs: $("#lcObs").value });
  vendo = null;
  if (rv === "excluir" && confirm("Excluir este lançamento?")) await post("excluir_lanc", { id: vendo.id });
});

/* lancar avulso */
$("#btnAvulso").addEventListener("click", () => {
  $("#avEmp").innerHTML = D.empresas.map(e => `<option value="${e.id}">${esc(e.nome)}</option>`).join("");
  $("#avComp").value = comp; $("#avValor").value = ""; $("#dlgAvulso").showModal();
});
$("#dlgAvulso").addEventListener("close", async () => {
  if ($("#dlgAvulso").returnValue !== "ok") return;
  const v = lerValor($("#avValor").value);
  await post("lancar_avulso", { emp: $("#avEmp").value, tipo: $("#avTipo").value, comp: $("#avComp").value, valor: isNaN(v) ? null : v });
});

/* ---------- EM ABERTO ---------- */
$("#buscaAb").addEventListener("input", desenhar);
function desenharAbertos() {
  const q = norm($("#buscaAb").value);
  const grupos = {};
  D.lanc.filter(l => falta(l) > 0.005).forEach(l => (grupos[l.emp] = grupos[l.emp] || []).push(l));
  let linhas = Object.entries(grupos).map(([id, ls]) => ({ e: emp[id] || { nome: "?" }, ls: ls.sort((a, b) => a.venc.localeCompare(b.venc)) }))
    .filter(x => !q || norm(x.e.nome).includes(q))
    .map(x => ({ ...x, total: x.ls.reduce((a, l) => a + falta(l), 0), atraso: Math.max(0, ...x.ls.map(diasAtraso)) }))
    .sort((a, b) => b.atraso - a.atraso || b.total - a.total);
  const total = linhas.reduce((a, x) => a + x.total, 0);
  $("#abResumo").textContent = linhas.length ? `${linhas.length} empresa(s) · R$ ${brl(total)}` : "";
  $("#tabAb tbody").innerHTML = linhas.map(x => `<tr class="${x.atraso > 0 ? "atraso" : "aberto"}">
    <td><b>${esc(x.e.nome)}</b>${x.e.contato ? `<span class="sub">${esc(x.e.contato)}</span>` : ""}</td>
    <td>${x.ls.map(l => `<span class="item-ab" data-ver="${l.id}" title="Clique para ver">${refTxt(l)} · R$ ${brl(falta(l))}${situacao(l) === "parcial" || pago(l) > 0 ? " (parcial)" : ""}</span>`).join(" ")}</td>
    <td class="num"><b>${brl(x.total)}</b></td>
    <td>${x.atraso > 0 ? `<span class="selo atraso">${x.atraso} dia(s)</span>` : `<span class="selo aberto">no prazo</span>`}</td>
    <td class="acoes"><button class="btn mini zap" data-cobrar="${x.e.id}" data-canal="whatsapp" ${x.e.whatsapp ? "" : `title="Sem WhatsApp no cadastro: abre o WhatsApp para você escolher o contato"`}>WhatsApp</button>
      <button class="btn-link" data-cobrar="${x.e.id}" data-canal="email">E-mail</button>
      <button class="btn-link" data-cobrar="${x.e.id}" data-canal="">Copiar texto</button></td></tr>`).join("");
  $("#abVazio").hidden = !!linhas.length;
}
$("#tabAb").addEventListener("click", async e => {
  const c = e.target.closest("[data-cobrar]");
  if (c) {
    const r = await post("cobrar", { emp: c.dataset.cobrar, canal: c.dataset.canal });
    if (r.texto && !c.dataset.canal) { try { await navigator.clipboard.writeText(r.texto); toast("Texto da cobrança copiado."); } catch { prompt("Copie o texto:", r.texto); } }
    return;
  }
  const v = e.target.closest("[data-ver]"); if (v) abrirLanc(v.dataset.ver);
});

/* ---------- EMPRESAS ---------- */
$("#buscaEmp").addEventListener("input", desenhar);
function desenharEmpresas() {
  const q = norm($("#buscaEmp").value);
  const ls = D.empresas.filter(e => !q || norm(e.nome + " " + e.contato).includes(q)).sort((a, b) => norm(a.nome).localeCompare(norm(b.nome)));
  const ativas = D.empresas.filter(e => e.ativo);
  $("#empResumo").textContent = `${ativas.length} ativa(s) · R$ ${brl(ativas.reduce((a, e) => a + e.valor, 0))} por mês`;
  $("#tabEmp tbody").innerHTML = ls.map(e => `<tr class="${e.ativo ? "" : "inativa"}">
    <td><b>${esc(e.nome)}</b>${e.cnpj ? `<span class="sub">${esc(e.cnpj)}</span>` : ""}</td><td>${esc(e.contato)}</td>
    <td>${e.whatsapp ? esc(e.whatsapp) : '<span class="falta">sem WhatsApp</span>'}${e.email ? `<span class="sub">${esc(e.email)}</span>` : ""}</td>
    <td class="num">${brl(e.valor)}</td><td>${e.ativo ? '<span class="selo ok">Ativa</span>' : '<span class="selo">Inativa</span>'}</td>
    <td class="acoes"><button class="btn-link" data-editar="${e.id}">Editar</button></td></tr>`).join("");
  $("#histReaj").innerHTML = D.reajustes.length ? `<table class="tabela mini-tab"><thead><tr><th>Data</th><th>Empresa</th><th class="num">De</th><th class="num">Para</th><th>%</th><th>A partir</th></tr></thead><tbody>` +
    D.reajustes.slice().reverse().map(r => `<tr><td>${dataBr(r.data)}</td><td>${esc(r.nome)}</td><td class="num">${brl(r.de)}</td><td class="num">${brl(r.para)}</td><td>${brl(r.pct)}%</td><td>${r.desde.slice(5)}/${r.desde.slice(0, 4)}</td></tr>`).join("") + "</tbody></table>"
    : `<p class="dica">Nenhum reajuste ainda.</p>`;
}
let editandoEmp = null;
function abrirEmpresa(e) {
  editandoEmp = e;
  $("#empTitulo").textContent = e ? "Editar empresa" : "Nova empresa";
  $("#emNome").value = e?.nome || ""; $("#emContato").value = e?.contato || ""; $("#emCnpj").value = e?.cnpj || "";
  $("#emValor").value = e ? brl(e.valor) : ""; $("#emZap").value = e?.whatsapp || ""; $("#emEmail").value = e?.email || "";
  $("#emAtivo").checked = e ? e.ativo : true; $("#emObs").value = e?.obs || ""; $("#emGrupo").value = e?.grupo || grupo; $("#emExcluir").hidden = !e;
  $("#dlgEmp").showModal();
}
$("#btnNovaEmp").addEventListener("click", () => abrirEmpresa(null));
$("#tabEmp").addEventListener("click", e => { const b = e.target.closest("[data-editar]"); if (b) abrirEmpresa(emp[b.dataset.editar]); });
$("#dlgEmp").addEventListener("close", async () => {
  const rv = $("#dlgEmp").returnValue;
  if (rv === "ok") await post("empresa", { empresa: { id: editandoEmp?.id, nome: $("#emNome").value, contato: $("#emContato").value, cnpj: $("#emCnpj").value,
    valor: lerValor($("#emValor").value), whatsapp: $("#emZap").value, email: $("#emEmail").value, ativo: $("#emAtivo").checked, obs: $("#emObs").value, grupo: $("#emGrupo").value } });
  if (rv === "excluir" && editandoEmp && confirm(`Excluir ${editandoEmp.nome}?\n(Se ela já pagou alguma vez, marque como inativa em vez de excluir.)`)) await post("excluir_empresa", { id: editandoEmp.id });
});

/* reajuste */
function previaReaj() {
  const pct = lerValor($("#rjPct").value), ids = $$("#rjLista input:checked").map(i => i.value);
  const antes = ids.reduce((a, id) => a + emp[id].valor, 0);
  $("#rjPrevia").textContent = isNaN(pct) || !ids.length ? "" : `${ids.length} empresa(s): de R$ ${brl(antes)} para R$ ${brl(antes * (1 + pct / 100))} por mês.`;
}
$("#btnReajuste").addEventListener("click", () => {
  $("#rjLista").innerHTML = D.empresas.filter(e => e.ativo).map(e => `<label class="marcar"><input type="checkbox" value="${e.id}" checked> ${esc(e.nome)} <small>R$ ${brl(e.valor)}</small></label>`).join("");
  const [a, m] = hojeIso.split("-"); $("#rjDesde").value = `${a}-${m}`; $("#rjPct").value = ""; previaReaj();
  $("#dlgReaj").showModal();
});
$("#rjLista").addEventListener("change", previaReaj); $("#rjPct").addEventListener("input", previaReaj);
$("#rjTodas").addEventListener("click", () => { $$("#rjLista input").forEach(i => i.checked = true); previaReaj(); });
$("#rjNenhuma").addEventListener("click", () => { $$("#rjLista input").forEach(i => i.checked = false); previaReaj(); });
$("#dlgReaj").addEventListener("close", async () => {
  if ($("#dlgReaj").returnValue !== "ok") return;
  const ids = $$("#rjLista input:checked").map(i => i.value), pct = lerValor($("#rjPct").value);
  if (!confirm(`Aplicar ${brl(pct)}% em ${ids.length} empresa(s) a partir de ${$("#rjDesde").value.split("-").reverse().join("/")}?`)) return;
  await post("reajuste", { ids, pct, desde: $("#rjDesde").value, arredondar: $("#rjArred").checked });
});

/* ---------- CONFIG ---------- */
function desenharConfig() {
  if (document.activeElement && document.activeElement.closest("#aba-config")) return;
  const c = D.config;
  $("#cfEsc").value = c.escritorio || ""; $("#cfCnpj").value = c.cnpj || ""; $("#cfCid").value = c.cidade || "";
  $("#cfDia").value = c.dia_venc; $("#cfDia13").value = c.dia_venc_13; $("#cfPix").value = c.pix || ""; $("#cfMsg").value = c.msg_cobranca || ""; $("#cfForma").value = c.forma_padrao || "PIX";
}
$("#btnSalvarCfg").addEventListener("click", () => post("config", { config: { escritorio: $("#cfEsc").value, cnpj: $("#cfCnpj").value, cidade: $("#cfCid").value,
  dia_venc: +$("#cfDia").value, dia_venc_13: +$("#cfDia13").value, pix: $("#cfPix").value, forma_padrao: $("#cfForma").value, msg_cobranca: $("#cfMsg").value } }).then(r => r.ok !== false && toast("Configurações salvas.")));

/* ---------- geral ---------- */
function desenhar() {
  const aba = $(".aba.ativa").dataset.aba;
  if (aba === "mes") desenharMes();
  if (aba === "abertos") desenharAbertos();
  if (aba === "empresas") desenharEmpresas();
  if (aba === "config") desenharConfig();
}
carregar();
setInterval(() => fetch("/api/ping", { method: "POST" }).catch(() => {}), 20000);

// observacao direto na folha do mes: salva ao sair do campo ou com Enter
$("#tabMes").addEventListener("change", async e => {
  const i = e.target.closest(".obs-in"); if (!i) return;
  await post("editar_lanc", { id: i.dataset.obs, obs: i.value });
});
$("#tabMes").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.closest(".obs-in")) e.target.blur();
});

/* Ctrl+P: abre a janela de impressao (escolher impressora) so com o relatorio da tela aberta */
async function imprimirPlanilha() {
  const aba = $(".aba.ativa")?.dataset.aba;
  const tipo = { abertos: "abertos", empresas: "empresas" }[aba] || "mes";
  if (parseFloat(D.versao || "0") < 1.7) {   // servidor antigo ainda rodando: ele geraria o Excel
    alert("O programa precisa ser reiniciado para o Ctrl+P funcionar.\n\nFeche o Honorários e abra de novo pelo atalho.");
    return;
  }
  toast("Abrindo a impressão…");
  const r = await fetch("/api/planilha", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tipo, comp, formato: "html", grupo }) }).then(x => x.json()).catch(() => ({}));
  if (!r.html) { toast(r.msg || "Não foi possível preparar a impressão."); return; }
  let f = $("#quadroImpressao");
  if (f) f.remove();
  f = document.createElement("iframe");
  f.id = "quadroImpressao";
  f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  document.body.appendChild(f);
  f.onload = () => setTimeout(() => { f.contentWindow.focus(); f.contentWindow.print(); }, 150);
  f.srcdoc = r.html;
}
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "p") {
    e.preventDefault(); e.stopPropagation();
    imprimirPlanilha();
  }
}, true);
