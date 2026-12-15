# -*- coding: utf-8 -*-
"""RAS lê do banco (Worker portal-api) no endereço novo, com o arquivo dist/ como rede de segurança.

RasOffline.lerDados(arquivo, tipo) substitui o fetch("dist/...json") do boot():
  - fora de portal.moraisengenhariaeconstrucao.com: SÓ o arquivo, /api nunca é chamado;
  - no endereço novo: GET /api/ras/<chave>/modo (token no cabeçalho X-Sessao, nunca na URL);
    usarNovo=true (o servidor decide: modo "novo", ou "teste" com ADM/MASTER) -> /api/ras/<chave>/dados;
    qualquer outra resposta, erro ou formato estranho -> arquivo.

Roda o ras-offline.js no Node (vm) com navegador e fetch de mentira. Sem Node, pula.
Mesmo teste da RAS-FINANCEIRO (commit 41d06e5), com a chave desta RAS: semanal.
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

HARNESS = r"""
const vm = require("vm"), fs = require("fs");
const E = JSON.parse(fs.readFileSync(0, "utf8"));
function armazem(ini){ const m = Object.assign({}, ini || {});
  return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; }
const local = armazem(E.local);
const pedidos = [];
function elemento(){ return { style: {}, className: "", innerHTML: "", textContent: "", appendChild(){} }; }
function resposta(v){
  if (v === "rede") throw new Error("sem rede");
  if (v === undefined || v === null) return { ok: false, status: 404, json: async () => ({}) };
  if (v && v.__status) return { ok: false, status: v.__status, json: async () => (v.corpo || {}) };
  if (v === "nao-json") return { ok: true, status: 200, json: async () => { throw new SyntaxError("x"); } };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(v)) };
}
const ctx = {
  WRITE_ENDPOINT: "https://script.google.com/macros/s/TESTE/exec",
  location: { pathname: E.pasta || "/RAS-SEMANAL/", protocol: "https:", hostname: E.host },
  localStorage: local, sessionStorage: armazem({}),
  navigator: { onLine: true },
  document: { readyState: "loading", hidden: false, body: { appendChild(){} }, head: { appendChild(){} },
              createElement: () => elemento(), addEventListener(){} },
  window: null, console,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  AbortController, URL, Date, JSON, Promise, Math, encodeURIComponent, decodeURIComponent,
  atob: s => Buffer.from(s, "base64").toString("binary"),
  fetch: async (url, op) => {
    const h = (op && op.headers) || {};
    pedidos.push({ url: String(url), sessao: h["X-Sessao"] || null });
    if (!(String(url) in E.rotas)) return resposta(undefined);
    return resposta(E.rotas[String(url)]);
  },
  toast: () => {}
};
ctx.window = { addEventListener(){} };
vm.createContext(ctx);
vm.runInContext("var window = this.window;", ctx);
vm.runInContext(fs.readFileSync(E.js, "utf8"), ctx, { filename: "ras-offline.js" });
const R = ctx.window.RasOffline;
(async () => {
  const out = { lidos: [] };
  if (E.paralelo) {   // como o boot() das RAS com dois arquivos: Promise.all
    out.lidos = await Promise.all(E.ler.map(([arq, tipo]) =>
      R.lerDados(arq, tipo).catch(e => ({ __erro: String(e && e.message || e) }))));
    E.ler = [];
  }
  for (const [arq, tipo] of E.ler) {
    try { out.lidos.push(await R.lerDados(arq, tipo)); }
    catch (e) { out.lidos.push({ __erro: String(e && e.message || e) }); }
  }
  out.pedidos = pedidos;
  process.stdout.write(JSON.stringify(out));
})();
"""


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode()


def token(tipo="GERAL"):
    p = {"u": "fulano.teste", "t": tipo, "a": ["RAS LÍDERES"], "exp": int(time.time() * 1000) + 3600_000}
    return b64(p) + "." + "assinatura-de-teste"


def sessao_json(tok):
    return json.dumps({"token": tok, "login": "fulano.teste", "tipo": "GERAL"})


ARQ = "dist/data_atividades.json"
DO_ARQUIVO = {"geradoEm": "2026-12-10T10:00:00", "statusOptions": [], "setorOptions": [],
              "atividades": [{"id": "arq-1"}]}
DO_BANCO = {"geradoEm": "2026-12-10T10:05:00", "statusOptions": [], "setorOptions": [],
            "atividades": [{"id": "banco-1"}]}
MODO = "/api/ras/semanal/modo"
DADOS = "/api/ras/semanal/dados?tipo=atividades"


def rodar(host, rotas, ler=((ARQ, "atividades"),), local=None, pasta=None, paralelo=False):
    if local is None:
        local = {"morais_sessao": sessao_json(token())}
    entrada = {"js": str(JS), "host": host, "rotas": rotas, "ler": [list(x) for x in ler],
               "local": local, "pasta": pasta, "paralelo": paralelo}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(entrada), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout)


def urls(r):
    return [p["url"] for p in r["pedidos"]]


def test_endereco_antigo_nunca_chama_a_api_mesmo_com_modo_novo():
    rotas = {ARQ: DO_ARQUIVO, MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO}
    r = rodar(ANTIGO, rotas)
    assert urls(r) == [ARQ]
    assert r["lidos"][0]["atividades"][0]["id"] == "arq-1"


def test_endereco_novo_modo_antigo_le_o_arquivo():
    rotas = {ARQ: DO_ARQUIVO, MODO: {"modo": "antigo", "usarNovo": False}, DADOS: DO_BANCO}
    r = rodar(NOVO, rotas)
    assert MODO in urls(r) and DADOS not in urls(r)
    assert r["lidos"][0]["atividades"][0]["id"] == "arq-1"


def test_modo_novo_le_do_banco_com_token_no_cabecalho():
    tok = token()
    rotas = {ARQ: DO_ARQUIVO, MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO}
    r = rodar(NOVO, rotas, local={"morais_sessao": sessao_json(tok)})
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"
    assert ARQ not in urls(r), "com o banco respondendo, o arquivo não precisa ser baixado"
    api = [p for p in r["pedidos"] if p["url"].startswith("/api/ras/")]
    assert len(api) == 2 and all(p["sessao"] == tok for p in api)
    assert all(tok not in p["url"] for p in r["pedidos"]), "token nunca vai na URL"


def test_modo_teste_segue_a_decisao_do_servidor():
    # o servidor só diz usarNovo=true no "teste" para ADM/MASTER (tipo assinado no token)
    sim = rodar(NOVO, {ARQ: DO_ARQUIVO, MODO: {"modo": "teste", "usarNovo": True}, DADOS: DO_BANCO})
    nao = rodar(NOVO, {ARQ: DO_ARQUIVO, MODO: {"modo": "teste", "usarNovo": False}, DADOS: DO_BANCO})
    assert sim["lidos"][0]["atividades"][0]["id"] == "banco-1"
    assert nao["lidos"][0]["atividades"][0]["id"] == "arq-1" and DADOS not in urls(nao)


@pytest.mark.parametrize("falha_modo,falha_dados", [
    ("rede", None), ({"__status": 401}, None), ({"__status": 500}, None), ("nao-json", None),
    ({"modo": "novo"}, None),                                  # sem usarNovo: não arrisca
    (None, "rede"), (None, {"__status": 503, "corpo": {"erro": "ESPELHO_VAZIO"}}),
    (None, "nao-json"), (None, {"geradoEm": "x"}),             # sem a lista "atividades"
    (None, {"atividades": "lixo"}), (None, []),
])
def test_api_falha_cai_no_arquivo(falha_modo, falha_dados):
    rotas = {ARQ: DO_ARQUIVO,
             MODO: falha_modo if falha_modo is not None else {"modo": "novo", "usarNovo": True},
             DADOS: falha_dados if falha_dados is not None else DO_BANCO}
    r = rodar(NOVO, rotas)
    assert r["lidos"][0]["atividades"][0]["id"] == "arq-1"
    assert ARQ in urls(r)


def test_sem_sessao_e_sem_cracha_le_o_arquivo_sem_perguntar_o_modo():
    rotas = {ARQ: DO_ARQUIVO, "/api/sessao": {"ok": False, "erro": "SEM_CADASTRO"},
             MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO}
    r = rodar(NOVO, rotas, local={})
    assert MODO not in urls(r) and DADOS not in urls(r)
    assert r["lidos"][0]["atividades"][0]["id"] == "arq-1"


def test_sem_sessao_pega_pelo_cracha_e_le_do_banco():
    tok = token()
    rotas = {ARQ: DO_ARQUIVO,
             "/api/sessao": {"ok": True, "token": tok, "sessao": {"login": "fulano.teste", "tipo": "GERAL"}},
             MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO}
    r = rodar(NOVO, rotas, local={})
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"


def test_arquivo_tambem_falhando_propaga_o_erro_para_o_boot_usar_o_exemplo():
    r = rodar(NOVO, {MODO: {"modo": "antigo", "usarNovo": False}})
    assert "__erro" in r["lidos"][0]
    r = rodar(ANTIGO, {})
    assert "__erro" in r["lidos"][0]


def test_modo_perguntado_uma_vez_para_dois_arquivos_e_obras_valida_a_lista_obras():
    obras_banco = {"geradoEm": "2026-12-10T10:05:00", "statusOptions": [], "obras": [{"id": "ob-banco"}]}
    rotas = {ARQ: DO_ARQUIVO, "dist/data_obras.json": {"obras": [{"id": "ob-arq"}]},
             MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO,
             "/api/ras/semanal/dados?tipo=obras": obras_banco}
    r = rodar(NOVO, rotas, ler=((ARQ, "atividades"), ("dist/data_obras.json", "obras")))
    assert urls(r).count(MODO) == 1
    assert r["lidos"][1]["obras"][0]["id"] == "ob-banco"


@pytest.mark.parametrize("pasta,chave", [
    ("/RAS-SEMANAL/", "semanal"), ("/RAS-FINANCEIRO/", "financeiro"), ("/RAS-COMPRAS/", "compras"),
    ("/RAS-PROJETOS/", "projetos"), ("/RAS-POS-OBRAS/", "posobra"), ("/RAS-OBRAS/", "obras"),
])
def test_chave_sai_da_pasta_do_site(pasta, chave):
    rotas = {ARQ: DO_ARQUIVO, f"/api/ras/{chave}/modo": {"modo": "novo", "usarNovo": True},
             f"/api/ras/{chave}/dados?tipo=atividades": DO_BANCO}
    r = rodar(NOVO, rotas, pasta=pasta)
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"


def test_pasta_desconhecida_nao_chama_a_api():
    r = rodar(NOVO, {ARQ: DO_ARQUIVO}, pasta="/OUTRA-COISA/")
    assert urls(r) == [ARQ]


def test_boot_le_os_dois_arquivos_pelo_lerDados():
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    assert 'RasOffline.lerDados("dist/data_atividades.json", "atividades"' in html
    assert 'RasOffline.lerDados("dist/data_obras.json", "obras"' in html
    assert 'fetch("dist/data_atividades.json")' not in html
    assert 'fetch("dist/data_obras.json")' not in html


# ---- Esta RAS lê DOIS arquivos ao mesmo tempo (Promise.all no boot): atividades e obras ----
ARQ_OB = "dist/data_obras.json"
OB_ARQUIVO = {"geradoEm": "2026-12-10T10:00:00", "statusOptions": [], "liberadaOptions": [],
              "obras": [{"id": "ob-arq"}]}
OB_BANCO = {"geradoEm": "2026-12-10T10:05:00", "statusOptions": [], "liberadaOptions": [],
            "obras": [{"id": "ob-banco"}]}
DADOS_OB = "/api/ras/semanal/dados?tipo=obras"
DOIS = ((ARQ, "atividades"), (ARQ_OB, "obras"))


def test_dois_arquivos_em_paralelo_perguntam_o_modo_uma_vez_e_leem_do_banco():
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: OB_ARQUIVO, MODO: {"modo": "novo", "usarNovo": True},
             DADOS: DO_BANCO, DADOS_OB: OB_BANCO}
    r = rodar(NOVO, rotas, ler=DOIS, paralelo=True)
    assert urls(r).count(MODO) == 1
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"
    assert r["lidos"][1]["obras"][0]["id"] == "ob-banco"
    # o arquivo de atividades não é lido; o de obras só para o aviso "sem par em Documentos" (doc), que o banco não tem
    assert ARQ not in urls(r)
    assert "doc" not in r["lidos"][1]["obras"][0]


def test_obras_do_banco_pegam_o_aviso_de_documentos_do_arquivo_pelo_id():
    """14/12/2026: o doc (sem par em Documentos) vem do fetch_ras.py; lendo do banco, as obras o pegam do arquivo."""
    arq = {"obras": [{"id": "ob-1", "doc": {"status": "ok"}},
                     {"id": "ob-2", "doc": {"status": "sugestao", "sugestoes": [{"endereco": "X"}]}}]}
    banco = {"obras": [{"id": "ob-2", "nome": "do banco"}, {"id": "ob-1"}, {"id": "ob-3"}]}
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: arq, MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO, DADOS_OB: banco}
    r = rodar(NOVO, rotas, ler=DOIS, paralelo=True)
    ob = r["lidos"][1]["obras"]
    assert [o["id"] for o in ob] == ["ob-2", "ob-1", "ob-3"] and ob[0]["nome"] == "do banco"
    assert ob[0]["doc"]["status"] == "sugestao" and ob[1]["doc"] == {"status": "ok"} and "doc" not in ob[2]
    # banco que já traz o doc não relê o arquivo
    banco2 = {"obras": [{"id": "ob-1", "doc": {"status": "nao_encontrado"}}]}
    r = rodar(NOVO, dict(rotas, **{DADOS_OB: banco2}), ler=DOIS, paralelo=True)
    assert ARQ_OB not in urls(r) and r["lidos"][1]["obras"][0]["doc"]["status"] == "nao_encontrado"


def test_dois_arquivos_em_paralelo_sem_sessao_pegam_pelo_cracha():
    tok = token()
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: OB_ARQUIVO,
             "/api/sessao": {"ok": True, "token": tok, "sessao": {"login": "fulano.teste", "tipo": "GERAL"}},
             MODO: {"modo": "novo", "usarNovo": True}, DADOS: DO_BANCO, DADOS_OB: OB_BANCO}
    r = rodar(NOVO, rotas, ler=DOIS, paralelo=True, local={})
    assert urls(r).count(MODO) == 1
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"
    assert r["lidos"][1]["obras"][0]["id"] == "ob-banco"


def test_modo_antigo_le_os_dois_arquivos():
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: OB_ARQUIVO, MODO: {"modo": "antigo", "usarNovo": False},
             DADOS: DO_BANCO, DADOS_OB: OB_BANCO}
    r = rodar(NOVO, rotas, ler=DOIS, paralelo=True)
    assert DADOS not in urls(r) and DADOS_OB not in urls(r)
    assert r["lidos"][0]["atividades"][0]["id"] == "arq-1"
    assert r["lidos"][1]["obras"][0]["id"] == "ob-arq"


def test_endereco_antigo_le_os_dois_arquivos_sem_api():
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: OB_ARQUIVO, MODO: {"modo": "novo", "usarNovo": True},
             DADOS: DO_BANCO, DADOS_OB: OB_BANCO}
    r = rodar(ANTIGO, rotas, ler=DOIS, paralelo=True)
    assert sorted(urls(r)) == sorted([ARQ, ARQ_OB])


@pytest.mark.parametrize("falha_ob", ["rede", {"__status": 404, "corpo": {"erro": "SEM_OBRAS"}},
                                      {"__status": 503}, "nao-json", {"obras": "lixo"},
                                      {"atividades": [{"id": "x"}]}])   # lista errada para obras
def test_obras_falhando_cai_so_obras_no_arquivo(falha_ob):
    rotas = {ARQ: DO_ARQUIVO, ARQ_OB: OB_ARQUIVO, MODO: {"modo": "novo", "usarNovo": True},
             DADOS: DO_BANCO, DADOS_OB: falha_ob}
    r = rodar(NOVO, rotas, ler=DOIS, paralelo=True)
    assert r["lidos"][0]["atividades"][0]["id"] == "banco-1"
    assert r["lidos"][1]["obras"][0]["id"] == "ob-arq"
    assert ARQ_OB in urls(r) and ARQ not in urls(r)


def test_ao_vivo_rele_sem_perder_semana():
    """Outra tela gravou nesta RAS: o ras-offline.js chama rasAoVivoRecarregar,
    que relê só do banco (soBanco), mantém a semana escolhida e a rolagem."""
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    js = (RAIZ / "ras-offline.js").read_text(encoding="utf-8")
    assert "window.rasAoVivoRecarregar" in html
    assert "await boot(semana)" in html
    assert "soBanco:true" in html
    assert "if(manter) return;" in html
    assert "window.rasAoVivoRecarregar" in js
    assert "'mudou'" in js or '"mudou"' in js
