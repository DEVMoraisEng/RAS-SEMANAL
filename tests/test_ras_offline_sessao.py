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
  location: { pathname: "/RAS-SEMANAL/", protocol: "https:", hostname: E.host || "devmoraiseng.github.io" },
  localStorage: local, sessionStorage: sessao,
  navigator: { onLine: true },
  document: { readyState: "loading", hidden: false, body: { appendChild(){} }, head: { appendChild(){} },
              createElement: t => (t === "div" ? faixa : elemento()), addEventListener(){} },
  window: null, console,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  AbortController, URL, Date, JSON, Promise, Math, encodeURIComponent, decodeURIComponent, atob: s => Buffer.from(s, "base64").toString("binary"),
  fetch: async (url, op) => { fetches.push(url);
    if (url === "/api/sessao") { if (E.api === "rede") throw new Error("sem rede");
      return { ok: !!(E.api && E.api.ok), json: async () => E.api || {} }; }
    return { ok: true }; },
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
  out.guardada = local.getItem("morais_sessao");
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


def rodar(passos, local=None, sessao=None, host=None, api=None):
    entrada = {"js": str(JS), "passos": passos, "local": local or {}, "sessao": sessao or {},
               "host": host, "api": api}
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


# ---- entrada única no endereço novo (10/12): a RAS pega a sessão pelo crachá da Cloudflare ----
NOVO = "portal.moraisengenhariaeconstrucao.com"


def api_ok(tok):
    return {"ok": True, "token": tok, "sessao": {"login": "fulano.teste", "tipo": "GERAL", "acessos": ["RAS COMPRAS"]}}


def test_endereco_novo_sem_sessao_pega_pelo_cracha_e_envia():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], host=NOVO, api=api_ok(tok))
    envios = [u for u in r["fetches"] if not u.startswith("/api/")]   # /api/ras/<chave>/modo: ver test_ras_gravar_worker
    assert "/api/sessao" in r["fetches"]
    assert len(envios) == 1 and "action=create" in envios[0] and "token=" in envios[0]
    assert r["pendentes"] == 0
    assert json.loads(r["guardada"])["token"] == tok and json.loads(r["guardada"])["login"] == "fulano.teste"


def test_endereco_novo_sem_cadastro_ou_sem_rede_guarda_e_nao_envia():
    for api in ({"ok": False, "erro": "SEM_CADASTRO"}, "rede", {"ok": True, "token": "sem-ponto"}):
        r = rodar([{"enviar": CRIAR}, {"drenar": True}], host=NOVO, api=api)
        assert [u for u in r["fetches"] if u != "/api/sessao"] == []
        assert r["pendentes"] == 1 and r["guardada"] is None
        assert "Entre no portal" in r["faixa"]


def test_endereco_antigo_nunca_chama_a_api():
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], api=api_ok(token()))
    assert "/api/sessao" not in r["fetches"] and r["fetches"] == [] and r["pendentes"] == 1


def test_com_sessao_valida_nao_chama_a_api():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}], host=NOVO, api=api_ok(token()),
              local={"morais_sessao": sessao_json(tok)})
    envios = [u for u in r["fetches"] if not u.startswith("/api/ras/")]
    assert "/api/sessao" not in r["fetches"] and len(envios) == 1 and "token=" in envios[0]


def test_endereco_novo_nao_manda_duas_vezes_com_drenar_repetido():
    tok = token()
    r = rodar([{"enviar": CRIAR}, {"drenar": True}, {"drenar": True}], host=NOVO, api=api_ok(tok))
    assert len([u for u in r["fetches"] if not u.startswith("/api/")]) == 1
