# -*- coding: utf-8 -*-
"""Nome curto do responsável, sem nome de pessoa no código (10/12/2026).

Antes o fetch_ras.py tinha uma regra fixa por pessoa (Hudson, Lohany, Júlio,
João Vitor, Felipe, Paula). Agora a regra é genérica:
  - primeiro nome;
  - primeiro + segundo quando o segundo forma nome composto comum
    (João Vitor, João Marcos, José Arthur, Ana Paula...);
  - se dois responsáveis diferentes caem no mesmo nome curto, os dois passam
    a usar primeiro + segundo nome (pulando "de", "da", "dos"...).
Acento fica como veio do Notion.
"""
import inspect
import json
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import fetch_ras  # noqa: E402


def test_primeiro_nome_e_acento_preservado():
    assert fetch_ras.curto("Júlio César Gomes de Morais Filho") == "Júlio"
    assert fetch_ras.curto("Lohany Souza") == "Lohany"
    assert fetch_ras.curto("Felipe Bercan") == "Felipe"
    assert fetch_ras.curto("Paula Morais") == "Paula"
    assert fetch_ras.curto("Hudson Ribeiro") == "Hudson"
    assert fetch_ras.curto("Hudson") == "Hudson"


def test_nome_composto_comum_usa_os_dois():
    assert fetch_ras.curto("João Vitor Morais") == "João Vitor"
    assert fetch_ras.curto("joão vitor") == "João Vitor"          # 1ª letra maiúscula (11/12)
    assert fetch_ras.curto("João Marcos Silva") == "João Marcos"
    assert fetch_ras.curto("José Arthur Lima") == "José Arthur"
    assert fetch_ras.curto("Pedro Henrique Alves") == "Pedro Henrique"
    # "Ana Paula" é composto; "Paula Morais" não (Morais não é prenome)
    assert fetch_ras.curto("Ana Paula Souza") == "Ana Paula"
    assert fetch_ras.curto("Paula Morais") == "Paula"


def test_vazio_e_varias_pessoas():
    assert fetch_ras.curto("") == ""
    assert fetch_ras.curto("   ") == ""
    assert fetch_ras.curto(None) == ""
    # coluna people com 2 pessoas chega "A, B": vale a primeira
    assert fetch_ras.curto("Júlio César Gomes, João Vitor Morais") == "Júlio"


def test_colisao_usa_primeiro_e_segundo_nome():
    m = fetch_ras.curtos(["Felipe Bercan", "Felipe Souza", "Lohany Souza"])
    assert m == {"Felipe Bercan": "Felipe Bercan", "Felipe Souza": "Felipe Souza",
                 "Lohany Souza": "Lohany"}
    # partícula não vira "segundo nome"
    m = fetch_ras.curtos(["Ana de Souza", "Ana Lima"])
    assert m == {"Ana de Souza": "Ana Souza", "Ana Lima": "Ana Lima"}
    # mesmo nome repetido (mesma conta) não é colisão
    assert fetch_ras.curtos(["Paula Morais", "Paula Morais"]) == {"Paula Morais": "Paula"}
    # "Ana Paula X" e "Paula Y" não colidem: Ana Paula x Paula
    m = fetch_ras.curtos(["Ana Paula Souza", "Paula Morais"])
    assert m == {"Ana Paula Souza": "Ana Paula", "Paula Morais": "Paula"}


def test_nomes_de_hoje_continuam_iguais():
    """Contas plausíveis do Notion -> exatamente os nomes que o site mostra hoje."""
    contas = ["Júlio César Gomes de Morais Filho", "João Vitor Morais", "Hudson Ribeiro",
              "Lohany Souza", "Felipe Bercan", "Paula Morais"]
    m = fetch_ras.curtos(contas)
    assert sorted(m.values()) == sorted(["Júlio", "João Vitor", "Hudson", "Lohany", "Felipe", "Paula"])


def _nomes_publicados():
    d = json.loads((RAIZ / "dist" / "data_atividades.json").read_text(encoding="utf-8"))
    return {a["responsavel"] for a in d["atividades"] if a.get("responsavel")}


def _nomes_seed():
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    return set(re.findall(r'"responsavel": "([^"]+)"', html))


def test_nomes_do_json_publicado_e_do_seed_sao_ponto_fixo():
    """O dist publicado e o SEED_ATIV já estão em nome curto: rodar a regra de
    novo sobre eles não pode mudar nenhum."""
    nomes = _nomes_publicados() | _nomes_seed()
    assert nomes >= {"Júlio", "João Vitor", "Hudson", "Lohany", "Felipe", "Paula"}
    m = fetch_ras.curtos(sorted(nomes))
    assert {k: v for k, v in m.items() if k != v} == {}


def test_build_atividades_aplica_colisao_no_conjunto(monkeypatch):
    def pessoa(nome, setor):
        return {"id": nome, "properties": {
            "Nome": {"type": "title", "title": [{"plain_text": "x"}]},
            "Setor": {"type": "select", "select": {"name": setor}},
            "Responsável": {"type": "people", "people": [{"name": nome}] if nome else []},
        }}
    monkeypatch.setattr(fetch_ras, "query", lambda db: [
        pessoa("Felipe Bercan", "Projetos e Desenvolvimento"),
        pessoa("Felipe Souza", "Comercial"),
        pessoa("João Vitor Morais", "Diretoria"),
        pessoa("", "Suprimentos"),
    ])
    out = [a["responsavel"] for a in fetch_ras.build_atividades()]
    assert out == ["Felipe Bercan", "Felipe Souza", "João Vitor", ""]


def test_regra_nao_tem_nome_de_pessoa():
    # só o CÓDIGO (docstring e comentário podem citar exemplo)
    fonte = ""
    for fn in (fetch_ras.curto, fetch_ras.curtos, fetch_ras._com_mais_um_nome, fetch_ras._partes):
        fonte += inspect.getsource(fn).replace(fn.__doc__ or "", "")
    fonte += repr(sorted(fetch_ras.SEGUNDO_NOME_COMPOSTO))
    fonte = "\n".join(l.split("#")[0] for l in fonte.splitlines())
    for nome in ("hudson", "lohany", "julio", "júlio", "felipe", "joao vitor", "joão vitor"):
        assert nome not in fonte.lower(), nome


def test_conta_em_minusculo_aparece_com_maiuscula():
    # conta do Notion cadastrada em minúsculo (caso real de 11/12/2026)
    assert fetch_ras.curto("felipe berçan") == "Felipe"
    assert fetch_ras.curto("joão vítor x") == "João Vítor"
    assert fetch_ras.curtos(["felipe de souza", "Felipe Lima"]) == {
        "felipe de souza": "Felipe Souza", "Felipe Lima": "Felipe Lima"}
