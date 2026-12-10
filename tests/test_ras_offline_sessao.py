# -*- coding: utf-8 -*-
"""ras-offline.js manda o token de sessão do portal (trava de 10/12/2026).

O Apps Script da RAS passou a recusar gravação sem o token "morais_sessao" do
portal. Como o envio é no-cors (a recusa não é visível na tela), a fila NÃO
pode mandar sem token: mandaria, marcaria "enviado" e a alteração sumiria.

Roda o ras-offline.js no Node (vm) com navegador de mentira. Sem Node, pula.
Este arquivo é IGUAL nas seis RAS.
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

HARNESS = r"""
const vm = require("vm"), fs = require("fs");
const E = JSON.parse(fs.readFileSync(0, "utf8"));
function armazem(ini){ const m = Object.assign({}, ini || {});
  return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; }, _m: m }; }
const local = armazem(E.local), sessao = armazem(E.sessao);
const fetches = [], handlers = {};
function elemento(){ return { style: {}, className: "", innerHTML: "", textContent: "", appendChild(){}, }; }
const faixa = elemento();
const ctx = {
  WRITE_ENDPOINT: "https://script.google.com/macros/s/TESTE/exec",
  location: { pathname: "/RAS-SEMANAL/", protocol: "https:", hostname: "devmoraiseng.github.io" },
  localStorage: local, sessionStorage: sessao,
  navigator: { onLine: true },
  document: { readyState: "loading", hidden: false, body: { appendChild(){} }, head: { appendChild(){} },
              createElement: t => (t === "div" ? faixa : elemento()), addEventListener(){} },
  window: null, console,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  AbortController, URL, Date, JSON, Promise, Math, encodeURIComponent, decodeURIComponent, atob: s => Buffer.from(s, "base64").toString("binary"),
  fetch: async (url, op) => { fetches.push(url); return { ok: true }; },
  toast: () => {}
};
ctx.window = { addEventListener: (ev, fn) => { (handlers[ev] = handlers[ev] || []).push(fn); } };
vm.createContext(ctx);
vm.runInContext("var window = this.window;", ctx);
vm.runInContext(fs.readFileSync(E.js, "utf8"), ctx, { filename: "ras-offline.js" });
const R = ctx.window.RasOffline;
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  const out = {};
  for (const passo of E.passos) {
    if (passo.enviar) R.enviar(passo.enviar, passo.meta || null);
    if (passo.login) { local.setItem("morais_sessao", passo.login); (handlers.storage || []).forEach(f => f({ key: "morais_sessao" })); }
    if (passo.aplicar) out.aplicado = R.aplicar(passo.aplicar);
    for (let i = 0; i < 20; i++) await tick();
    if (passo.drenar) { await R.drenar(); for (let i = 0; i < 20; i++) await tick(); }
  }
  out.fetches = fetches; out.pendentes = R.pendentes(); out.faixa = faixa.innerHTML;
  out.fila = local.getItem("ras_ops::/RAS-SEMANAL/") || "";
  out.onde = R.onde();
  process.stdout.write(JSON.stringify(out));
})();
"""


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode()


def token(exp_ms=None, sem_exp=False):
    p = {"u": "fulano.teste", "t": "GERAL", "a": ["RAS"]}
    if not sem_exp:
        p["exp"] = exp_ms if exp_ms is not None else int(time.time() * 1000) + 3600_000
    return b64(p) + "." + "assinatura-de-teste"   # a assinatura quem confere é o servidor


def sessao_json(tok):
    return json.dumps({"token": tok, "login": "fulano.teste", "nome": "Fulano", "tipo": "GERAL"})


CRIAR = {"action": "create", "atividade": "Teste", "setor": "Paula", "status": "A Fazer"}


def rodar(passos, local=None, sessao=None):
    entrada = {"js": str(JS), "passos": passos, "local": local or {}, "sessao": sessao or {}}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(entrada), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_sem_sessao_nao_envia_e_guarda():
    r = rodar([{"enviar": CRIAR}, {"drenar": True}])
    assert r["fetches"] == [], "mandou sem sessão: o servidor recusa e a fila perderia a alteração"
    assert r["pendentes"] == 1
    assert "Entre no portal" in r["faixa"]
    assert "guardada" in r["onde"]


def test_sessao_no_localstorage_envia_com_token():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], local={"morais_sessao": sessao_json(tok)})
    assert len(r["fetches"]) == 1
    assert "token=" + tok.replace("=", "%3D") in r["fetches"][0] or "token=" + tok in r["fetches"][0]
    assert "action=create" in r["fetches"][0]
    assert r["pendentes"] == 0
    assert tok not in r["fila"], "o token não pode ficar gravado na fila"
    assert "opId" in r["fila"]          # controle: a fila existe e foi lida


def test_sessao_no_sessionstorage_tambem_vale():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], sessao={"morais_sessao": sessao_json(tok)})
    assert len(r["fetches"]) == 1 and "token=" in r["fetches"][0]


@pytest.mark.parametrize("tok", [
    token(exp_ms=int(time.time() * 1000) - 60_000),   # vencido
    token(sem_exp=True),                              # sem exp: o servidor recusa
    "lixo-sem-ponto",
    "",
])
def test_sessao_invalida_nao_envia(tok):
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], local={"morais_sessao": sessao_json(tok)})
    assert r["fetches"] == []
    assert r["pendentes"] == 1


def test_sessao_json_quebrado_nao_derruba():
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], local={"morais_sessao": "{nao-e-json"})
    assert r["fetches"] == [] and r["pendentes"] == 1


def test_login_em_outra_aba_libera_a_fila():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}, {"login": sessao_json(tok)}, {"drenar": True}])
    assert len(r["fetches"]) == 1 and "token=" in r["fetches"][0]
    assert r["pendentes"] == 0


def test_leitura_continua_sem_sessao():
    """Sem login a tela continua mostrando os dados e o que foi preenchido aqui."""
    item = {"id": "local-1", "nome": "Teste", "status": "A Fazer"}
    r = rodar([{"enviar": CRIAR, "meta": {"localId": "local-1", "item": item}},
               {"aplicar": {"ativ": [{"id": "pub-1", "nome": "Publicada"}], "geradoEm": "2026-12-10T10:00:00"}}])
    ids = [x["id"] for x in r["aplicado"]["ativ"]]
    assert ids == ["pub-1", "local-1"]
    assert r["fetches"] == []
