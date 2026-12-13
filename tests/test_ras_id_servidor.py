# -*- coding: utf-8 -*-
"""13/12 — criação enviada ao Worker: a tela adota o id do servidor.

O Worker devolve o id da criação (local-<uuid> até a fila criar no Notion). Com ele:
  - estado() = "servidor" (a tela não manda esperar a próxima atualização);
  - editar/apagar logo depois de criar viram update/delete com esse id (não se perdem);
  - depois de recarregar, a cópia local não duplica o item que já veio do banco;
  - item local-<uuid> que só existe no banco (outro aparelho) também edita pelo servidor.
"""
import json
import subprocess

from test_ras_gravar_worker import HARNESS, JS, NODE, NOVO, MODO, GRAVAR, SESSAO, AS, pytestmark  # noqa: F401

SID = "local-11112222-3333-4444-5555-666677778888"
FIM = """(async () => {
  for (const d of E.envios) { R.enviar(d); await espera(); }"""
PASSOS = """(async () => {
  const out = {};
  R.enviar({ action: "create", atividade: "Teste", obra: "X" }, { localId: "local-abc-123", item: { nome: "Teste" } });
  await espera();
  out.estado = R.estado("local-abc-123");
  out.editou = R.editarCriacao("local-abc-123", "status", "Feito"); await espera();
  out.estadoSid = R.estado(E.sid);
  const ap = R.aplicar({ ativ: [{ id: E.sid, nome: "Teste" }], obras: [{ id: "obra-1" }], geradoEm: "" });
  out.ativ = ap.ativ;
  const ap2 = R.aplicar({ ativ: [], obras: [], geradoEm: "" });
  out.ativSemBanco = ap2.ativ;
  if (E.doBanco) {
    await R.lerDados("dist/x.json", "atividades");
    out.depoisDoBanco = R.aplicar({ ativ: [{ id: "435c5ab532d380000000000000000001", nome: "Teste" }], obras: [], geradoEm: "" }).ativ;
    out.pendentes = R.pendentes();
    process.stdout.write(JSON.stringify(out)); return;
  }
  out.apagou = R.cancelarCriacao("local-abc-123"); await espera();
  out.outroAparelho = R.editarCriacao("local-99998888-7777-6666-5555-444433332222", "nome", "Y"); await espera();
  out.pedidos = pedidos.filter(p => p.url.indexOf("/gravar") >= 0).map(p => p.corpo);
  out.pendentes = R.pendentes();
  process.stdout.write(JSON.stringify(out));
})();"""




def rodar(gravar_resp, do_banco=False):
    js = HARNESS[:HARNESS.index(FIM)] + PASSOS
    dados = MODO.replace("/modo", "/dados")
    entrada = {"js": str(JS), "host": NOVO, "rotas": {MODO: {"modo": "novo", "usarNovo": True}, GRAVAR: gravar_resp, AS: {},
                                                     dados: {"atividades": [], "obras": []}},
               "envios": [], "local": SESSAO, "endpoint": AS, "sid": SID, "doBanco": do_banco}
    r = subprocess.run([NODE, "-e", js], input=json.dumps(entrada), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


def test_criacao_enviada_adota_o_id_do_servidor_e_edita_apaga_por_ele():
    r = rodar({"ok": True, "caminho": "banco", "id": SID})
    assert r["estado"] == "servidor" and r["estadoSid"] == "servidor"
    assert r["editou"] is True and r["apagou"] is True
    acoes = [(p["action"], p.get("id"), p.get("field"), p.get("value")) for p in r["pedidos"]]
    assert acoes[0][0] == "create"
    assert ("update", SID, "status", "Feito") in acoes
    assert ("delete", SID, None, None) in acoes
    assert r["pendentes"] == 0


def test_recarregar_nao_duplica_o_item_que_ja_veio_do_banco():
    r = rodar({"ok": True, "caminho": "banco", "id": SID})
    assert [x["id"] for x in r["ativ"]] == [SID]
    # sem o item no banco ainda: a cópia local aparece com o id do servidor (editar já vai para ele)
    assert [x["id"] for x in r["ativSemBanco"]] == [SID]


def test_item_do_banco_criado_em_outro_aparelho_edita_pelo_servidor():
    r = rodar({"ok": True, "caminho": "banco", "id": SID})
    assert r["outroAparelho"] is True
    assert {"action": "update", "id": "local-99998888-7777-6666-5555-444433332222", "field": "nome", "value": "Y"}.items() <= \
        next(p for p in r["pedidos"] if p.get("value") == "Y").items()


def test_apps_script_sem_id_continua_como_antes():
    r = rodar({"ok": True, "caminho": "antigo"})   # resposta sem id: nada muda
    assert r["estado"] == "enviado" and r["editou"] is False


def test_lido_do_banco_a_copia_local_sai_mesmo_com_o_id_do_notion():
    """Depois que a fila cria a página, o banco traz o id do Notion e não o local-<uuid>: a cópia local não volta."""
    r = rodar({"ok": True, "caminho": "banco", "id": SID}, do_banco=True)
    assert [x["id"] for x in r["depoisDoBanco"]] == ["435c5ab532d380000000000000000001"]
    assert r["pendentes"] == 0
