# -*- coding: utf-8 -*-
"""RAS grava pelo Worker portal-api (sem Apps Script) no endereço novo, quando o servidor manda (usarNovo).

RasOffline.enviar -> fila -> mandar():
  - fora de portal.moraisengenhariaeconstrucao.com: GET no-cors ao Apps Script, como sempre;
  - no endereço novo com usarNovo=true: POST /api/ras/<chave>/gravar (FormData, token só no cabeçalho X-Sessao);
  - 200 = enviado; 401/5xx/sem rede = fica na fila; outra recusa (403/400) = sai da fila com aviso;
  - usarNovo=false ou modo sem resposta: Apps Script, como hoje.
Roda o ras-offline.js no Node (vm). Sem Node, pula.
"""
import base64
import json
import pathlib
import shutil
import subprocess
import time

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
JS = RAIZ / "ras-offline.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="sem Node para rodar o ras-offline.js")

NOVO = "portal.moraisengenhariaeconstrucao.com"
ANTIGO = "devmoraiseng" + ".github.io"
AS = "https://script.google.com/macros/s/TESTE/exec"
MODO = "/api/ras/semanal/modo"
GRAVAR = "/api/ras/semanal/gravar"

HARNESS = r"""
const vm = require("vm"), fs = require("fs");
const E = JSON.parse(fs.readFileSync(0, "utf8"));
function armazem(ini){ const m = Object.assign({}, ini || {});
  return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; }
const local = armazem(E.local);
const pedidos = [], avisos = [];
function elemento(){ return { style: {}, className: "", innerHTML: "", textContent: "", appendChild(){}, remove(){},
  classList: { add(){}, remove(){}, toggle(){} }, setAttribute(){}, querySelector: () => null }; }
const ctx = {
  WRITE_ENDPOINT: E.endpoint,
  location: { pathname: "/RAS-SEMANAL/", protocol: "https:", hostname: E.host },
  localStorage: local, sessionStorage: armazem({}),
  navigator: { onLine: true },
  document: { readyState: "loading", hidden: false, body: { appendChild(){} }, head: { appendChild(){} },
              createElement: () => elemento(), getElementById: () => null, querySelector: () => null, addEventListener(){} },
  window: null, console: { log(){}, warn(){}, error(){} },
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  AbortController, URL, Date, JSON, Promise, Math, FormData, encodeURIComponent, decodeURIComponent,
  atob: s => Buffer.from(s, "base64").toString("binary"),
  fetch: async (url, op) => {
    op = op || {};
    const h = op.headers || {};
    const corpo = op.body instanceof FormData ? Object.fromEntries([...op.body.entries()]) : null;
    pedidos.push({ url: String(url), metodo: op.method || "GET", modo: op.mode || null, sessao: h["X-Sessao"] || null, corpo });
    const chave = String(url).split("?")[0];
    const v = E.rotas[chave];
    if (v === "rede" || v === undefined) throw new Error("sem rede");
    const st = (v && v.__status) || 200;
    return { ok: st < 300, status: st, json: async () => JSON.parse(JSON.stringify((v && v.corpo) || v)) };
  },
  toast: (m) => avisos.push(m)
};
ctx.window = { addEventListener(){} };
vm.createContext(ctx);
vm.runInContext("var window = this.window;", ctx);
vm.runInContext(fs.readFileSync(E.js, "utf8"), ctx, { filename: "ras-offline.js" });
const R = ctx.window.RasOffline;
const espera = async () => { for (let i = 0; i < 60; i++) await new Promise(r => setImmediate(r)); };
(async () => {
  for (const d of E.envios) { R.enviar(d); await espera(); }
  process.stdout.write(JSON.stringify({ pedidos, avisos, pendentes: R.pendentes() }));
})();
"""


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode()


def token():
    p = {"u": "fulano.teste", "t": "GERAL", "a": ["RAS SEMANAL"], "exp": int(time.time() * 1000) + 3600_000}
    return b64(p) + "." + "assinatura-de-teste"


TOK = token()
SESSAO = {"morais_sessao": json.dumps({"token": TOK, "login": "fulano.teste", "tipo": "GERAL"})}
UPD = {"action": "update", "id": "3bcc5ab532d38038a2cee4d4733f4187", "field": "status", "value": "Feito"}


def rodar(host, rotas, envios=(UPD,), endpoint=AS):
    entrada = {"js": str(JS), "host": host, "rotas": rotas, "envios": list(envios), "local": SESSAO, "endpoint": endpoint}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(entrada), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


def de(r, prefixo):
    return [p for p in r["pedidos"] if p["url"].startswith(prefixo)]


def test_endereco_antigo_segue_no_apps_script_e_nao_pergunta_o_modo():
    r = rodar(ANTIGO, {AS: {}, MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: {"ok": True}})
    assert not de(r, "/api/")
    [p] = de(r, AS)
    assert p["modo"] == "no-cors" and r["pendentes"] == 0


def test_modo_antigo_no_endereco_novo_segue_no_apps_script():
    r = rodar(NOVO, {AS: {}, MODO: {"modo": "antigo", "usarNovo": False}, GRAVAR: {"ok": True}})
    assert not de(r, GRAVAR) and len(de(r, AS)) == 1


def test_modo_novo_grava_pelo_worker_com_token_so_no_cabecalho():
    r = rodar(NOVO, {AS: {}, MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: {"ok": True}})
    assert not de(r, AS), "com usarNovo o Apps Script não é chamado"
    [p] = de(r, GRAVAR)
    assert p["metodo"] == "POST" and p["sessao"] == TOK
    assert "token" not in p["corpo"] and TOK not in p["url"]
    assert {k: p["corpo"][k] for k in UPD} == UPD and p["corpo"]["opId"]
    assert r["pendentes"] == 0


def test_modo_perguntado_uma_vez_para_varios_envios():
    outro = dict(UPD, value="Pendente")
    r = rodar(NOVO, {MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: {"ok": True}}, envios=(UPD, outro))
    assert len(de(r, MODO)) == 1 and len(de(r, GRAVAR)) == 2


@pytest.mark.parametrize("resp", ["rede", {"__status": 401}, {"__status": 500}, {"__status": 502, "corpo": {"erro": "APPS_SCRIPT"}}])
def test_falha_passageira_fica_na_fila(resp):
    r = rodar(NOVO, {MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: resp})
    assert r["pendentes"] == 1 and not de(r, AS)


@pytest.mark.parametrize("resp", [{"__status": 403, "corpo": {"erro": "SEM_PERMISSAO"}},
                                  {"__status": 400, "corpo": {"erro": "ID_INVALIDO"}}])
def test_recusa_do_servidor_sai_da_fila_com_aviso(resp):
    r = rodar(NOVO, {MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: resp})
    assert r["pendentes"] == 0
    assert any(resp["corpo"]["erro"] in a for a in r["avisos"])


def test_modo_sem_resposta_usa_o_apps_script_e_pergunta_de_novo():
    r = rodar(NOVO, {AS: {}, MODO: "rede"}, envios=(UPD, dict(UPD, value="Pendente")))
    assert len(de(r, AS)) == 2 and len(de(r, MODO)) == 2 and not de(r, GRAVAR)
