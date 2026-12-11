# -*- coding: utf-8 -*-
"""Líderes de cada setor vêm dos DADOS, não de lista fixa (10/12/2026).

Abre o index.html de verdade no Chromium (Playwright), servindo os arquivos do
repositório e um data_atividades.json de mentira, e confere:
  - subtítulo do bloco = responsáveis das últimas 8 semanas do setor, do mais
    frequente para o menos, juntados com ", " e " e ";
  - setor sem atividade: subtítulo vazio, sem "undefined" nem " · " solto;
  - select de Responsável = líderes do setor + o valor atual da atividade;
  - modal, coparticipação e QUADROS_RAS.semanal.resp usam a mesma lista;
  - sem dados ainda: lista vazia + valor atual (nunca a lista fixa antiga).
Sem Playwright/Chromium, pula.
"""
import datetime
import json
import mimetypes
import pathlib

import pytest

pw = pytest.importorskip("playwright.sync_api")

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://ras.test/RAS-SEMANAL/"


def segunda(semanas_atras=0):
    hoje = datetime.date.today()
    seg = hoje - datetime.timedelta(days=hoje.weekday())
    return (seg - datetime.timedelta(weeks=semanas_atras)).isoformat()


def ativ(i, setor, resp, sem, status="A Fazer"):
    return {"id": f"t{i}", "nome": f"Atividade {i}", "setor": setor, "responsavel": resp,
            "prioridade": "Média", "status": status, "semana": sem, "obs": "", "origem": ""}


def dados():
    A, i = [], 0
    def add(setor, resp, sem):
        nonlocal i; i += 1; A.append(ativ(i, setor, resp, sem))
    # Diretoria: Ana 3x, Bruno 2x, Carla 1x (todas recentes)
    for s in (0, 1, 2): add("Diretoria", "Ana", segunda(s))
    for s in (0, 3): add("Diretoria", "Bruno", segunda(s))
    add("Diretoria", "Carla", segunda(4))
    # Comercial: Zeca nas 8 semanas mais recentes; "Antigo" só 12 semanas atrás
    for s in range(8): add("Comercial", "Zeca", segunda(s))
    add("Comercial", "Antigo", segunda(12))
    # Suprimentos: uma pessoa + uma atividade sem responsável (não conta)
    add("Suprimentos", "Paula", segunda(0))
    add("Suprimentos", "", segunda(0))
    # Financeiro, Pós Obra, Projetos: nenhuma atividade
    return {"geradoEm": "2026-12-10T10:00:00", "statusOptions": [], "atividades": A}


@pytest.fixture(scope="module")
def navegador():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # pragma: no cover
            pytest.skip(f"sem Chromium: {e}")
        yield b
        b.close()


def abrir(navegador, ativ_json):
    pg = navegador.new_page()

    def rota(route):
        url = route.request.url
        if not url.startswith(BASE):
            return route.abort()
        rel = url[len(BASE):].split("?")[0] or "index.html"
        if rel == "dist/data_atividades.json":
            if ativ_json is None:
                return route.fulfill(status=404, body="")
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(ativ_json, ensure_ascii=False))
        if rel == "dist/data_obras.json":
            return route.fulfill(status=200, content_type="application/json",
                                 body='{"obras": [], "statusOptions": []}')
        f = RAIZ / rel
        if not f.is_file():
            return route.fulfill(status=404, body="")
        return route.fulfill(status=200, body=f.read_bytes(),
                             content_type=mimetypes.guess_type(str(f))[0] or "text/plain")

    pg.route("**/*", rota)
    pg.goto(BASE + "index.html")
    pg.wait_for_function("typeof ATIV !== 'undefined' && document.querySelectorAll('.board').length > 0")
    return pg


def subtitulos(pg):
    return pg.evaluate("""() => Object.fromEntries([...document.querySelectorAll('.board')].map(b =>
        [b.querySelector('.bt').textContent.trim(), b.querySelector('.bmeta').textContent.trim()]))""")


def test_subtitulo_vem_dos_dados(navegador):
    pg = abrir(navegador, dados())
    try:
        sub = subtitulos(pg)
        assert sub["Diretoria"].startswith("Ana, Bruno e Carla · ")
        assert sub["Comercial"].startswith("Zeca · ")           # "Antigo" fora das 8 semanas
        assert sub["Suprimentos"].startswith("Paula · ")
        for vazio in ("Financeiro", "Pós Obra", "Projetos e Desenvolvimento"):
            assert sub[vazio] == "0 em aberto", (vazio, sub[vazio])
        txt = " ".join(sub.values())
        for velho in ("Júlio", "João Vitor", "Hudson", "Lohany", "Felipe", "undefined"):
            assert velho not in txt
    finally:
        pg.close()


def test_select_de_responsavel_usa_lideres_e_valor_atual(navegador):
    pg = abrir(navegador, dados())
    try:
        # linha da Diretoria na semana atual: select com os três líderes
        opts = pg.evaluate("""() => {
            const b = [...document.querySelectorAll('.board')].find(x => x.querySelector('.bt').textContent.trim()==='Diretoria');
            const s = b.querySelector('select.resp-select');
            return s ? {opts:[...s.options].map(o=>o.textContent), sel:s.value} : null; }""")
        assert opts == {"opts": ["Ana", "Bruno", "Carla"], "sel": "Ana"}
        # semana antiga: atividade do "Antigo" (fora da lista) aparece selecionada
        pg.evaluate(f"setWeek('{segunda(12)}')")
        opts = pg.evaluate("""() => {
            const b = [...document.querySelectorAll('.board')].find(x => x.querySelector('.bt').textContent.trim()==='Comercial');
            const s = b.querySelector('select.resp-select');
            return s ? {opts:[...s.options].map(o=>o.textContent), sel:s.value} : null; }""")
        assert opts == {"opts": ["Zeca", "Antigo"], "sel": "Antigo"}
    finally:
        pg.close()


def test_modal_coparticipacao_e_quadros(navegador):
    pg = abrir(navegador, dados())
    try:
        r = pg.evaluate("""() => {
            openModal('Diretoria');
            const radios = [...document.querySelectorAll('input[name="f_resp_r"]')].map(x=>x.value);
            const prim = getRespFromModal();
            document.getElementById('f_copart').checked = true; toggleCopart();
            const cp = Object.fromEntries([...document.querySelectorAll('.cp-resp')].map(s =>
                 [s.dataset.setor, [...s.options].map(o=>o.textContent)]));
            closeModal();
            openModal('Financeiro');
            const finInput = document.querySelector('#f_resp_wrap input');
            const fin = {editavel: !!finInput && !finInput.disabled};
            finInput.value = 'Nova Pessoa';
            fin.resp = getRespFromModal();
            closeModal();
            return {radios, prim, cp, fin,
                    quadro: respDoQuadro('semanal','Diretoria'),
                    quadroVazio: respDoQuadro('semanal','Financeiro'),
                    outra: respDoQuadro('financeiro','Ana Paula'),
                    setoresFin: QUADROS_RAS.financeiro.setores};
        }""")
        assert r["radios"] == ["Ana", "Bruno", "Carla"] and r["prim"] == "Ana"
        assert r["cp"]["Comercial"] == ["Zeca"]
        assert r["cp"]["Financeiro"] == [""]
        assert r["fin"] == {"editavel": True, "resp": "Nova Pessoa"}
        assert r["quadro"] == ["Ana", "Bruno", "Carla"]
        assert r["quadroVazio"] == []
        assert r["outra"] == ["Ana Paula"]
        assert r["setoresFin"] == ["Júlio Cesar", "Ana Paula", "Gustavo", "Lohany"]
    finally:
        pg.close()


def test_sem_dados_lista_vazia_mais_valor_atual(navegador):
    pg = abrir(navegador, dados())
    try:
        r = pg.evaluate("""() => { ATIV = [];
            return {vazio: lideresDoSetor('Diretoria'), comAtual: opcoesResp('Diretoria','Fulano'),
                    sub: subtituloSetor('Diretoria')}; }""")
        assert r == {"vazio": [], "comAtual": ["Fulano"], "sub": ""}
    finally:
        pg.close()


def test_sem_lista_fixa_no_codigo():
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    assert "const RESP_LOCK" not in html and "const SUBT" not in html
    assert '"Júlio e João Vitor"' not in html
    assert 'Diretoria:["Júlio","João Vitor"]' not in html.replace(" ", "")
