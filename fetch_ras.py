# -*- coding: utf-8 -*-
"""
fetch_ras.py
------------
Lê os bancos da RAS no Notion e gera os JSON que o site consome:
  dist/data_atividades.json
  dist/data_obras.json

O site lê apenas esses JSON (nada de token no navegador -> sem CORS).

USO LOCAL (teste):
    export NOTION_TOKEN="ntn_xxx"          # o SEU token (rotacione o que foi exposto)
    python3 fetch_ras.py                   # gera os JSON em ./dist

NO GITHUB ACTIONS:
    o token vem de secret; os DB IDs já estão abaixo (pode sobrescrever por env).
"""

import os, re, json, time, datetime, unicodedata, urllib.request, urllib.error

TOKEN = os.environ.get("NOTION_TOKEN", "").strip()
DB_ATIV  = os.environ.get("RAS_ATIVIDADES_DB_ID", "3b4c5ab532d380b2a5acd915bda9021c").strip()
DB_OBRAS = os.environ.get("RAS_OBRAS_DB_ID",      "3b4c5ab532d3806ba64bcf67f2dd4d6b").strip()
NOTION_VERSION = "2022-06-28"
# DOCUMENTOS (Gestão de Documentos do portal) — destino da Previsão de início.
DB_DOCS = os.environ.get("DOCUMENTOS_DB_ID", "32fc5ab532d380a0900dd7f4bfc619bd").strip()

def query(db):
    """Retorna todas as linhas do banco (com paginação)."""
    results, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        req = urllib.request.Request(
            f"https://api.notion.com/v1/databases/{db}/query",
            data=json.dumps(body).encode("utf-8"), method="POST")
        req.add_header("Authorization", "Bearer " + TOKEN)
        req.add_header("Notion-Version", NOTION_VERSION)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise SystemExit(f"Erro Notion {e.code}: {e.read().decode('utf-8')[:400]}")
        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
        time.sleep(0.2)
    return results

def pval(prop):
    """Lê o valor de uma propriedade seja qual for o tipo (tolerante a mudanças)."""
    if prop is None:
        return ""
    t = prop.get("type")
    if t == "title":       return "".join(x["plain_text"] for x in prop["title"])
    if t == "rich_text":   return "".join(x["plain_text"] for x in prop["rich_text"])
    if t == "select":      return (prop.get("select") or {}).get("name", "")
    if t == "status":      return (prop.get("status") or {}).get("name", "")
    if t == "multi_select": return ", ".join(o["name"] for o in prop.get("multi_select", []))
    if t == "date":        return (prop.get("date") or {}).get("start", "")
    if t == "checkbox":    return "Sim" if prop.get("checkbox") else "Não"
    if t == "number":      return prop.get("number")
    if t == "people":      return ", ".join(p.get("name", "") for p in prop.get("people", []))
    return ""

def g(props, *names):
    """Pega a 1ª propriedade existente entre os nomes dados (tolera renome/maiúsculas)."""
    for n in names:
        if n in props:
            return pval(props[n])
    return ""

def _sa(s):
    """minúsculo e sem acento, para comparar nomes com tolerância."""
    return "".join(c for c in unicodedata.normalize("NFD", s or "")
                   if unicodedata.category(c) != "Mn").lower().strip()


# Segundo nome que, junto com o primeiro, forma o nome pelo qual a pessoa é
# chamada (João Vitor, José Arthur, Ana Paula...). Lista de PRENOMES, não de
# pessoas: quem entra ou sai da empresa não muda nada aqui.
SEGUNDO_NOME_COMPOSTO = {"vitor", "victor", "paulo", "paula", "pedro", "marcos", "carlos",
                         "arthur", "lucas", "gabriel", "henrique"}
PARTICULAS = {"de", "da", "do", "das", "dos", "e"}


def _partes(nome_conta):
    """Palavras da 1ª pessoa do campo (people com várias vem 'A, B')."""
    primeira = (nome_conta or "").split(",")[0]
    # conta cadastrada em minúsculo no Notion ('felipe ...') aparece 'Felipe'
    return [w[:1].upper() + w[1:] for w in primeira.split()]


def curto(nome_conta):
    """Nome de conta do Notion (vem completo, ex.: 'Júlio César Gomes de
    Morais Filho') -> nome curto que o site mostra ('Júlio').

    Regra genérica (10/12/2026 — antes era uma regra fixa por pessoa):
      - primeiro nome;
      - primeiro + segundo, se o segundo é prenome de nome composto comum
        (SEGUNDO_NOME_COMPOSTO): 'João Vitor Morais' -> 'João Vitor'.
    Acento e caixa ficam como vieram do Notion. Vazio -> ''.
    Colisão entre duas contas (dois 'Felipe') é resolvida em curtos().
    """
    p = _partes(nome_conta)
    if not p:
        return ""
    if len(p) > 1 and _sa(p[1]) in SEGUNDO_NOME_COMPOSTO:
        return p[0] + " " + p[1]
    return p[0]


def _com_mais_um_nome(nome_conta, atual):
    """Nome curto + o próximo nome da conta que não é partícula (de, da...):
    'Felipe' de 'Felipe de Souza Lima' -> 'Felipe Souza'."""
    p = _partes(nome_conta)
    usados = len(atual.split())
    resto = [x for x in p[usados:] if _sa(x) not in PARTICULAS]
    return atual + (" " + resto[0] if resto else "")


def curtos(nomes_conta):
    """{nome da conta: nome curto} para um CONJUNTO de contas.

    Igual a curto(), mas se duas contas diferentes dariam o mesmo nome curto
    (dois 'Felipe ...'), as duas ganham mais um nome (o 1º sobrenome que não
    é partícula), para o site não juntar duas pessoas no mesmo líder.
    """
    unicos = sorted({n for n in nomes_conta if (n or "").strip()})
    base = {n: curto(n) for n in unicos}
    contas_por_curto = {}
    for n, c in base.items():
        contas_por_curto.setdefault(_sa(c), set()).add(n)
    return {n: (_com_mais_um_nome(n, c) if len(contas_por_curto[_sa(c)]) > 1 else c)
            for n, c in base.items()}


def build_atividades():
    out = []
    paginas = query(DB_ATIV)
    # nome curto calculado sobre TODAS as contas de uma vez (resolve colisão)
    mapa = curtos(g(pg["properties"], "Responsável", "Responsavel") for pg in paginas)
    for pg in paginas:
        P = pg["properties"]
        resp_raw = g(P, "Responsável", "Responsavel")
        out.append({
            "id":          pg["id"],
            "nome":        g(P, "Nome", "Atividade"),
            "setor":       g(P, "Setor"),
            "responsavel": mapa.get(resp_raw, "") or resp_raw,   # nome curto p/ casar no site
            "prioridade":  g(P, "Prioridade"),
            "status":      g(P, "Status"),
            "semana":      g(P, "Semana"),
            "obs":         g(P, "Observações", "Observacoes"),
            # ITEM 2 (03/09/2026) — de onde a atividade veio. A coluna Origem é
            # gravada pelo Code.gs quando a atividade nasce por coparticipação
            # ou vem replicada de outra RAS. Banco sem a coluna devolve "" e o
            # site simplesmente não mostra o selo.
            "origem":      g(P, "Origem"),
        })
    return out

def build_obras():
    out = []
    for pg in query(DB_OBRAS):
        P = pg["properties"]
        out.append({
            "id":          pg["id"],
            "nome":        g(P, "Nome", "Obra"),
            "cidade":      g(P, "CIDADE", "Cidade"),
            "setor":       g(P, "SETOR", "Setor"),
            "mes":         g(P, "Mês", "Mes"),
            "status":      g(P, "Status"),
            # ITEM 5 (03/09/2026) — colunas renomeadas no Notion:
            #   "Entrega prevista" -> "Previsão de início"
            #   "Prioritária"      -> "LIBERADA PARA INICIAR"
            # Os nomes antigos ficam na lista: banco ainda não renomeado
            # continua sendo lido sem erro.
            "previsao":    g(P, "Previsão de início", "Previsao de inicio",
                              "PREVISÃO DE INÍCIO", "Entrega prevista", "Entrega"),
            "liberada":    g(P, "LIBERADA PARA INICIAR", "Liberada para iniciar",
                              "Liberada", "Prioritária", "Prioritaria"),
            "obs":         g(P, "Observações", "Observacoes"),
        })
    return out

def status_options(db, *col_names):
    """Lê o schema do banco e devolve as opções da coluna Status na ORDEM
    definida no Notion. Funciona tanto para coluna do tipo 'status' quanto
    'select'. É isso que faz o dropdown do site espelhar o Notion: se você
    criar/renomear/remover uma opção lá, ela aparece/some no site sozinha.
    """
    req = urllib.request.Request(
        f"https://api.notion.com/v1/databases/{db}", method="GET")
    req.add_header("Authorization", "Bearer " + TOKEN)
    req.add_header("Notion-Version", NOTION_VERSION)
    try:
        with urllib.request.urlopen(req) as r:
            schema = json.loads(r.read().decode("utf-8")).get("properties", {})
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Erro Notion {e.code} (schema {db}): {e.read().decode('utf-8')[:400]}")
    for n in col_names:
        prop = schema.get(n)
        if not prop:
            continue
        t = prop.get("type")
        if t in ("status", "select"):
            return [o["name"] for o in (prop.get(t) or {}).get("options", [])]
    return []


# ===================== PREVISÃO DE INÍCIO -> DOCUMENTOS (07/10/2026) ==========
# A "Previsão de início" preenchida na aba Obras da RAS passa a preencher
# sozinha a coluna "PREVISÃO DE INÍCIO DE OBRA" da base DOCUMENTOS.
#   - Casamento pelo ENDEREÇO: nome da obra na RAS x título ENDEREÇO em
#     DOCUMENTOS, normalizados (sem acento, sem hífen, espaço entre letra e
#     número, sem zero à esquerda: "SV-24 QD 4 LT 1" == "SV 24 QD 04 LT 01").
#   - A RAS manda: se a data da RAS for diferente, DOCUMENTOS é atualizado.
#     Data vazia na RAS nunca apaga nada em DOCUMENTOS.
#   - Mesmo endereço com datas diferentes na RAS: não mexe e avisa no log.
#   - Qualquer erro aqui só vira aviso no log: os JSON da RAS saem sempre.
def _req(method, path, body=None):
    req = urllib.request.Request("https://api.notion.com/v1" + path,
                                 data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 method=method)
    req.add_header("Authorization", "Bearer " + TOKEN)
    req.add_header("Notion-Version", NOTION_VERSION)
    req.add_header("Content-Type", "application/json")
    for tent in range(3):
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and tent < 2:
                time.sleep(2 * (tent + 1)); continue
            raise RuntimeError(f"Notion {e.code}: {e.read().decode('utf-8')[:300]}")

def chave_endereco(s):
    s = _sa(s).upper()
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[0-9])|(?<=[0-9])(?=[A-Z])", " ", s)
    return " ".join((t.lstrip("0") or "0") if t.isdigit() else t for t in s.split())

def _achar_coluna(schema, *fragmentos):
    for frag in fragmentos:
        f = _sa(frag)
        for nome in schema:
            if _sa(nome) == f:
                return nome
    for frag in fragmentos:
        f = _sa(frag)
        for nome in schema:
            if f in _sa(nome):
                return nome
    return None

def _partes_end(k):
    """'TB 19 QD 50 LT 16 A' -> ('TB 19', '50', '16 A')"""
    t = k.split()
    pre, qd, lt, modo = [], [], [], "pre"
    for x in t:
        if x == "QD": modo = "qd"; continue
        if x == "LT": modo = "lt"; continue
        {"pre": pre, "qd": qd, "lt": lt}[modo].append(x)
    return " ".join(pre), " ".join(qd), " ".join(lt)

def _sugerir(k, setor_ras, docs):
    """Candidatos de DOCUMENTOS para um endereço da RAS sem par exato.
    Só sugere o MESMO lote: LT igual e, se os dois tiverem quadra, QD igual
    (lote vizinho nunca vira sugestão). Entre esses, ordena pela semelhança
    do texto e dá preferência a quem está no mesmo setor."""
    from difflib import SequenceMatcher
    pre, qd, lt = _partes_end(k)
    if not lt:
        return []
    sr = _sa(setor_ras).upper()
    cand = []
    for dk, d in docs.items():
        dpre, dqd, dlt = _partes_end(dk)
        if dlt != lt:
            continue
        if qd and dqd and qd != dqd:
            continue
        sc = SequenceMatcher(None, k, dk).ratio()
        ds = _sa(d["setor"]).upper()
        if sr and ds and (sr in ds or ds in sr or sr.split()[0] == ds.split()[0]):
            sc += 0.15
        if pre and dpre and pre.split()[0] == dpre.split()[0]:
            sc += 0.05
        if sc >= 0.6:
            cand.append((sc, d))
    cand.sort(key=lambda x: -x[0])
    return [{"endereco": d["endereco"], "setor": d["setor"]} for _, d in cand[:2]]

def sync_previsao_documentos(obras):
    """Devolve {chave_endereco: {"status": ok|sugestao|nao_encontrado, ...}}
    para o site mostrar o aviso — ou None se não deu para ler DOCUMENTOS."""
    if not DB_DOCS:
        print("PREVISÃO -> DOCUMENTOS: DOCUMENTOS_DB_ID vazio, pulando.")
        return None
    try:
        schema = _req("GET", f"/databases/{DB_DOCS}").get("properties", {})
        c_tit = next((n for n, p in schema.items() if p.get("type") == "title"), None)
        c_prev = _achar_coluna(schema, "PREVISÃO DE INÍCIO DE OBRA", "PREVISAO DE INICIO DE OBRA",
                               "PREVISÃO DE INÍCIO DA OBRA", "PREVISÃO DE INÍCIO")
        c_setor = _achar_coluna(schema, "SETOR")
        if not c_tit or not c_prev:
            print(f"PREVISÃO -> DOCUMENTOS: coluna não encontrada (título={c_tit!r} previsão={c_prev!r}).")
            return None
        tipo = schema[c_prev]["type"]
        if tipo not in ("date", "rich_text"):
            print(f"PREVISÃO -> DOCUMENTOS: coluna {c_prev!r} é do tipo {tipo!r}, não sei gravar.")

        # DOCUMENTOS: chave -> páginas
        docs, paginas = {}, {}
        for pg in query(DB_DOCS):
            P = pg["properties"]
            end = pval(P.get(c_tit))
            k = chave_endereco(end)
            if not k:
                continue
            docs.setdefault(k, {"endereco": end, "setor": pval(P.get(c_setor)) if c_setor else ""})
            paginas.setdefault(k, []).append(pg)

        # situação de cada obra da RAS (para o aviso no site)
        info = {}
        for o in obras:
            k = chave_endereco(o.get("nome"))
            if not k or k in info:
                continue
            if k in docs:
                info[k] = {"status": "ok"}
            else:
                sug = _sugerir(k, o.get("setor"), docs)
                info[k] = {"status": "sugestao", "sugestoes": sug} if sug else {"status": "nao_encontrado"}

        # endereço da RAS -> data (só obras com data)
        alvo, conflito = {}, set()
        for o in obras:
            d = (o.get("previsao") or "")[:10]
            k = chave_endereco(o.get("nome"))
            if not d or not k:
                continue
            if k in alvo and alvo[k] != d:
                conflito.add(k)
            alvo[k] = d
        for k in conflito:
            print(f"  ! {k}: aparece mais de uma vez na RAS com datas diferentes — não alterado.")
            alvo.pop(k, None)

        atualizadas, iguais = 0, 0
        if tipo in ("date", "rich_text"):
            for k, novo in alvo.items():
                for pg in paginas.get(k, []):
                    P = pg["properties"]
                    atual = pval(P.get(c_prev))
                    if tipo == "date":
                        if (atual or "")[:10] == novo:
                            iguais += 1; continue
                        valor = {"date": {"start": novo}}
                    else:
                        txt = "/".join(reversed(novo.split("-")))      # dd/mm/aaaa
                        if (atual or "").strip() == txt:
                            iguais += 1; continue
                        valor = {"rich_text": [{"type": "text", "text": {"content": txt}}]}
                    _req("PATCH", f"/pages/{pg['id']}", {"properties": {c_prev: valor}})
                    atualizadas += 1
                    print(f"  ✓ {pval(P.get(c_tit))}: {atual or '(vazio)'} -> {novo}")
                    time.sleep(0.35)
        n_sug = sum(1 for v in info.values() if v["status"] == "sugestao")
        n_nao = sum(1 for v in info.values() if v["status"] == "nao_encontrado")
        print(f"PREVISÃO -> DOCUMENTOS: {atualizadas} atualizada(s), {iguais} já certas | "
              f"sem par: {n_sug} com sugestão, {n_nao} não encontrada(s).")
        for k, v in sorted(info.items()):
            if v["status"] == "sugestao":
                print(f"  ? {k}  ->  talvez {v['sugestoes'][0]['endereco']}")
            elif v["status"] == "nao_encontrado":
                print(f"  · {k}: não encontrado em DOCUMENTOS")
        return info
    except (Exception, SystemExit) as e:
        print(f"PREVISÃO -> DOCUMENTOS: AVISO, sincronização não concluída ({e}). Os JSON da RAS saíram normalmente.")
        return None

def main():
    if not TOKEN:
        raise SystemExit("Defina NOTION_TOKEN (o seu token do Notion).")
    os.makedirs("dist", exist_ok=True)
    now = datetime.datetime.now().isoformat(timespec="seconds")

    ativ = build_atividades()
    ativ_status = status_options(DB_ATIV, "Status")
    json.dump({"geradoEm": now, "statusOptions": ativ_status, "atividades": ativ},
              open("dist/data_atividades.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"data_atividades.json  -> {len(ativ)} atividades | status: {ativ_status}")

    obras = build_obras()
    obras_status = status_options(DB_OBRAS, "Status")
    # Opções da coluna "LIBERADA PARA INICIAR" na ordem do Notion — é isso que
    # faz o <select> do site gravar exatamente "SIM"/"NÃO" como está lá.
    liberada_opts = status_options(DB_OBRAS, "LIBERADA PARA INICIAR",
                                   "Liberada para iniciar", "Liberada",
                                   "Prioritária", "Prioritaria")
    # Aviso no site: obra da RAS que não achou o endereço em DOCUMENTOS.
    docinfo = sync_previsao_documentos(obras)
    if docinfo is not None:
        for o in obras:
            o["doc"] = docinfo.get(chave_endereco(o.get("nome")), {"status": "nao_encontrado"})
    json.dump({"geradoEm": now, "statusOptions": obras_status,
               "liberadaOptions": liberada_opts, "obras": obras},
              open("dist/data_obras.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"data_obras.json       -> {len(obras)} obras | status: {obras_status}")
    print(f"  liberada: {liberada_opts}")


if __name__ == "__main__":
    main()
