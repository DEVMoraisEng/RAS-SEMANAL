/* ras-offline.js — RAS · Morais Engenharia  (IGUAL em todas as RAS)
 * ---------------------------------------------------------------------------
 * POR QUE EXISTE (21/09/2026): a internet caiu no meio da reunião e tudo o que
 * foi preenchido sumiu. O post() antigo mandava a gravação UMA vez e, se a rede
 * não estivesse lá, o pedido morria ali — e a tela, que só guardava tudo na
 * memória, perdia o resto ao recarregar.
 *
 * O que muda — o mesmo esquema do PORTAL-MORAIS:
 *   1) Toda gravação vira um item numa FILA guardada no navegador
 *      (localStorage) ANTES de tentar enviar. Fechar a aba, recarregar ou
 *      desligar o celular não perde nada.
 *   2) A fila é enviada em ordem, uma de cada vez, assim que der: ao abrir a
 *      página, quando a internet volta, a cada 20 s enquanto tiver item e toda
 *      vez que a aba volta para a frente.
 *   3) Ao abrir a página, o que ainda não está no arquivo publicado (dist/) é
 *      REAPLICADO por cima dos dados — quem recarrega vê o que preencheu, mesmo
 *      sem internet e mesmo antes do site republicar.
 *   4) O sw.js guarda o site e a última cópia dos dados, então a RAS ABRE sem
 *      internet (antes abria em branco ou com os dados de exemplo).
 *
 * Cada envio leva um "opId". Se a conexão cair DEPOIS de o Apps Script ter
 * gravado (o pedido chegou, a resposta não), a fila reenvia — e o Code.gs
 * reconhece o opId repetido e não cria a atividade duas vezes.
 *
 * ATENÇÃO — ORIGEM COMPARTILHADA: todos os sites DEVMoraisEng.github.io/...
 * (as RAS e o portal) dividem o MESMO localStorage. Por isso a chave da fila
 * leva a pasta do site ("/RAS-SEMANAL/") — cada RAS tem a sua fila e nenhuma
 * mexe na do portal ("morais_fila").
 *
 * SESSÃO DO PORTAL (10/12/2026): o Apps Script da RAS passou a recusar toda
 * gravação sem o token de sessão do portal ("morais_sessao", o mesmo que o
 * login.html grava). Antes qualquer pessoa com a URL /exec criava e apagava
 * atividades. O token é lido NA HORA do envio (nunca fica gravado na fila) e
 * vai no parâmetro "token". Sem token válido NADA é enviado: a alteração fica
 * guardada aqui e a faixa pede para entrar no portal. Mandar mesmo assim seria
 * pior — o envio é no-cors, a recusa do servidor não aparece aqui e a fila
 * marcaria "enviado": a alteração sumiria em silêncio.
 * ------------------------------------------------------------------------- */
(function(){
  "use strict";

  const PASTA  = location.pathname.replace(/[^/]*$/, "") || "/";   // "/RAS-SEMANAL/"
  const CHAVE  = "ras_ops::" + PASTA;
  const SESSAO = "morais_sessao";                       // a mesma chave do portal (app.js/login.html)
  const LOGIN_PORTAL = "/PORTAL-MORAIS/login.html";     // mesmo caminho nos dois endereços
  /* Depois de ENVIADA, a alteração continua sendo reaplicada na tela até
     aparecer um arquivo publicado gerado pelo menos MARGEM depois do envio —
     aí ela já está no Notion e o dado publicado passa a valer sozinho.
     A margem cobre a diferença de relógio entre o celular e o GitHub. */
  const MARGEM    = 3 * 60 * 1000;
  const VIDA_MAX  = 14 * 864e5;       // enviada há 14 dias e nunca publicada: descarta
  const TEMPO_MAX = 45000;            // um envio pendurado não pode travar a fila
  const INTERVALO = 20000;

  /* ---------------- armazenamento ---------------- */
  function ler(){
    try{ const a = JSON.parse(localStorage.getItem(CHAVE) || "[]"); return Array.isArray(a) ? a : []; }
    catch(e){ return []; }
  }
  function gravar(a){
    try{ localStorage.setItem(CHAVE, JSON.stringify(a)); return true; }
    catch(e){ console.warn("[ras-offline] não coube no navegador", e && e.name); return false; }
  }
  /* Mexe na fila SEMPRE relendo antes (outra aba pode ter mexido) e sem
     segurar a cópia através de um await — senão uma aba apagaria o que a
     outra acabou de guardar. */
  function mexer(fn){ const a = ler(); const r = fn(a); gravar(a); return r; }

  function novoId(){ return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 9); }
  function endpoint(){ try{ return (typeof WRITE_ENDPOINT !== "undefined" && WRITE_ENDPOINT) || ""; }catch(e){ return ""; } }
  function avisar(msg){ try{ if(typeof toast === "function") toast(msg); }catch(e){} }

  /* ---------------- sessão do portal ---------------- */
  /* exp de dentro do token (payload em base64url antes do ponto) — mesma
     leitura do tokenExp() do app.js do portal. Só serve para não mandar o que
     o servidor com certeza recusaria; quem CONFERE a assinatura é o servidor. */
  function expDoToken(tok){
    try{
      const p = String(tok || "").split(".")[0]; if(!p) return 0;
      const b = p.replace(/-/g, "+").replace(/_/g, "/"); const pad = b + "===".slice((b.length + 3) % 4);
      const txt = decodeURIComponent(Array.prototype.map.call(atob(pad), c => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2)).join(""));
      return Number(JSON.parse(txt).exp) || 0;
    }catch(e){ return 0; }
  }
  function tokenSessao(){
    let s = null;
    try{ s = JSON.parse(localStorage.getItem(SESSAO) || sessionStorage.getItem(SESSAO) || "null"); }catch(e){ s = null; }
    const tok = (s && typeof s.token === "string") ? s.token : "";
    if(!tok || tok.split(".").length !== 2) return "";
    const exp = expDoToken(tok);
    if(!exp || Date.now() > exp) return "";      // vencido ou sem validade: o servidor recusaria
    return tok;
  }

  /* 10/12 — ENTRADA ÚNICA: no endereço novo, quem abriu a RAS já passou pelo login da Cloudflare.
     Sem sessão aqui, pede ao /api/sessao (Worker portal-api, que confere o crachá e acha a pessoa no
     LOGINS) e guarda igual ao login do portal. No github.io nada muda (continua "Entre no portal"). */
  const HOST_NOVO = "portal.moraisengenhariaeconstrucao.com";
  let _ultimaBusca = 0, _buscando = null;
  function buscarSessao(){
    if(location.hostname !== HOST_NOVO) return Promise.resolve(false);
    if(_buscando) return _buscando;
    if(Date.now() - _ultimaBusca < 30000) return Promise.resolve(false);   // falhou há pouco: não insiste
    _ultimaBusca = Date.now();
    _buscando = (async () => {
      try{
        const r = await fetch("/api/sessao", { credentials:"same-origin", cache:"no-store" });
        const d = await r.json();
        if(!d || !d.ok || typeof d.token !== "string" || d.token.split(".").length !== 2) return false;
        try{ sessionStorage.removeItem(SESSAO); }catch(e){}
        localStorage.setItem(SESSAO, JSON.stringify(Object.assign({}, d.sessao || {}, { token: d.token })));
        return !!tokenSessao();
      }catch(e){ return false; }
      finally{ _buscando = null; }
    })();
    return _buscando;
  }

  /* 10/12 — LER DO BANCO: no endereço novo, a RAS pergunta ao Worker portal-api se já deve ler do
     banco (espelho do Notion no Supabase) em vez do arquivo dist/. Quem decide é o servidor:
     GET /api/ras/<chave>/modo -> { modo, usarNovo } (usarNovo = "novo", ou "teste" com ADM/MASTER no
     token assinado). Só com usarNovo === true busca /api/ras/<chave>/dados (mesmo formato do arquivo).
     Qualquer erro, demora ou formato estranho: lê o arquivo de sempre. No github.io: só o arquivo.
     O token vai no cabeçalho X-Sessao, nunca na URL. */
  const CHAVES_RAS = { "RAS-SEMANAL":"semanal", "RAS-FINANCEIRO":"financeiro", "RAS-COMPRAS":"compras",
                       "RAS-PROJETOS":"projetos", "RAS-POS-OBRAS":"posobra", "RAS-OBRAS":"obras" };
  const TEMPO_API = 8000;              // banco lento não pode segurar a tela: cai no arquivo
  let _modo = null;                    // uma pergunta de modo por carregamento da página
  function chaveRas(){ return CHAVES_RAS[(PASTA.split("/").filter(Boolean)[0] || "").toUpperCase()] || ""; }
  async function apiJson(url, tok){
    const ctl = (typeof AbortController !== "undefined") ? new AbortController() : null;
    const t = ctl ? setTimeout(() => ctl.abort(), TEMPO_API) : 0;
    try{
      const r = await fetch(url, { headers: { "X-Sessao": tok }, credentials:"same-origin", cache:"no-store",
                                   signal: ctl ? ctl.signal : undefined });
      if(!r || !r.ok) throw new Error("api " + (r && r.status));
      return await r.json();
    } finally { if(t) clearTimeout(t); }
  }
  async function doBanco(tipo){
    if(location.hostname !== HOST_NOVO) return null;
    const chave = chaveRas(); if(!chave) return null;
    let tok = tokenSessao();
    if(!tok && await buscarSessao()) tok = tokenSessao();
    if(!tok) return null;
    if(!_modo) _modo = apiJson(`/api/ras/${chave}/modo`, tok).catch(() => null);
    const m = await _modo;
    if(!m || m.usarNovo !== true) return null;
    const d = await apiJson(`/api/ras/${chave}/dados?tipo=${encodeURIComponent(tipo)}`, tok);
    const lista = tipo === "obras" ? "obras" : "atividades";
    if(!d || typeof d !== "object" || !Array.isArray(d[lista])) throw new Error("formato");
    _doBanco = true;                             // aplicar(): o banco já tem tudo o que o Worker aceitou
    return d;
  }
  /* 14/12/2026: o aviso "sem par em Documentos" (o.doc) é calculado pelo fetch_ras.py ao gerar o arquivo e o banco
     não tem. Lendo do banco, as obras pegam o doc do arquivo pelo id (sem o arquivo, ficam sem aviso, como antes). */
  async function completarDoArquivo(d, arquivo, tipo){
    if(tipo !== "obras" || !Array.isArray(d.obras) || d.obras.every(o => o && o.doc)) return;
    try{
      const r = await fetch(arquivo, { cache:"no-store" }); if(!r || !r.ok) return;
      const a = await r.json(), porId = {};
      (a && Array.isArray(a.obras) ? a.obras : []).forEach(o => { if(o && o.id && o.doc) porId[String(o.id).replace(/-/g,"")] = o.doc; });
      d.obras.forEach(o => { const doc = o && !o.doc && porId[String(o.id||"").replace(/-/g,"")]; if(doc) o.doc = doc; });
    }catch(e){ /* sem o arquivo: sem aviso */ }
  }
  /* Substitui o fetch("dist/...json") do boot(). Rejeita só se o ARQUIVO também falhar
     (aí o boot() usa os dados de exemplo, como antes). */
  /* 23/12/2026 — RESERVA NO APARELHO: a última leitura do banco fica guardada aqui e é ela que abre quando o banco não
     responde (ou sem internet). Antes a reserva era o arquivo dist/, que um robô copiava do Notion uma vez por dia. */
  const GUARDA = "ras-dados::" + PASTA;
  const chaveGuarda = arquivo => new URL(arquivo, location.href).href;
  async function guardar(arquivo, d){
    try{
      if(typeof caches === "undefined") return;
      const c = await caches.open(GUARDA);
      await c.put(chaveGuarda(arquivo), new Response(JSON.stringify(d), { headers:{ "content-type":"application/json" } }));
    }catch(e){ /* sem espaço: fica sem a reserva */ }
  }
  async function guardada(arquivo){
    try{
      if(typeof caches === "undefined") return null;
      const r = await (await caches.open(GUARDA)).match(chaveGuarda(arquivo));
      return r ? await r.json() : null;
    }catch(e){ return null; }
  }
  async function lerDados(arquivo, tipo, opts){
    /* 15/12 (ao vivo): releitura só do banco; sem o banco, a tela fica como está (o arquivo publicado é mais velho) */
    if(opts && opts.soBanco){ const d = await doBanco(tipo || "atividades"); if(!d) throw new Error("sem banco"); guardar(arquivo, d); return d; }
    try{ const d = await doBanco(tipo || "atividades"); if(d){ await completarDoArquivo(d, arquivo, tipo); guardar(arquivo, d); return d; } }
    catch(e){ console.warn("[ras-offline] banco indisponível, lendo o arquivo", e && e.message); }
    const m = _modo ? await _modo : null;
    if(!(m && m.usarNovo !== true)){
      const g = await guardada(arquivo);
      if(g){ avisar("Sem conexão com o portal: mostrando a última cópia guardada neste aparelho."); return g; }
    }
    const r = await fetch(arquivo);
    if(!r || !r.ok) throw new Error("arquivo " + (r && r.status));
    return r.json();
  }

  /* "2026-09-21T07:42:51" (sem fuso) = UTC, igual ao mostrarUltimaAtualizacao() */
  function msDe(iso){
    if(!iso) return 0;
    const d = new Date(iso + (/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? "" : "Z"));
    return isNaN(d) ? 0 : d.getTime();
  }

  /* ---------------- entrada: o post() da página chama isto ---------------- */
  function enviar(dados, meta){
    meta = meta || {};
    const op = {
      opId: novoId(), ts: Date.now(), enviado: 0,
      dados: Object.assign({}, dados),
      localId: meta.localId || null,
      item: meta.item ? Object.assign({}, meta.item) : null
    };
    op.dados.opId = op.opId;
    const coube = mexer(a => { a.push(op); return true; }) && ler().some(o => o.opId === op.opId);
    if(!coube){
      /* Navegador sem espaço (raríssimo): não dá pra guardar, então pelo menos
         tenta mandar direto, como era antes. */
      avisar("Atenção: o navegador está sem espaço — esta alteração NÃO ficou guardada.");
      mandar(op.dados);
      return op.opId;
    }
    pintar();
    drenar();
    return op.opId;
  }

  /* ---------------- envio ---------------- */
  /* 12/12 — GRAVAR SEM APPS SCRIPT: no endereço novo, com o servidor mandando ler do banco (usarNovo), o pedido
     vai ao Worker portal-api (POST /api/ras/<chave>/gravar, mesmos campos, token no cabeçalho X-Sessao). Quem
     decide se grava no banco, direto no Notion ou ainda pelo Apps Script é a configuração da RAS no servidor.
     Resposta: ok = enviado; 401 ou 5xx = fica na fila; outra recusa (sem permissão, id inválido) = sai da fila com
     aviso, igual ao Apps Script de hoje, que recusava calado. Sem rede ou fora do endereço novo: caminho de sempre. */
  async function modoNovo(tok){
    if(location.hostname !== HOST_NOVO) return false;
    const chave = chaveRas(); if(!chave) return false;
    if(!_modo) _modo = apiJson(`/api/ras/${chave}/modo`, tok).catch(() => null);
    const m = await _modo;
    if(!m) _modo = null;                         // sem resposta (rede, servidor): pergunta de novo no próximo envio
    return !!(m && m.usarNovo === true);
  }
  async function mandarWorker(dados, tok){
    const fd = new FormData();
    Object.entries(dados).forEach(([k, v]) => { if(k !== "token") fd.append(k, v == null ? "" : String(v)); });
    const ctl = (typeof AbortController !== "undefined") ? new AbortController() : null;
    const t = ctl ? setTimeout(() => ctl.abort(), TEMPO_MAX) : 0;
    try{
      const r = await fetch(`/api/ras/${chaveRas()}/gravar`, { method:"POST", body: fd, headers: { "X-Sessao": tok },
                                                               credentials:"same-origin", cache:"no-store",
                                                               signal: ctl ? ctl.signal : undefined });
      if(r.ok){ let j = null; try{ j = await r.json(); }catch(e){} return (j && typeof j === "object") ? j : true; }
      if(r.status === 401 || r.status >= 500) return false;
      let erro = ""; try{ erro = ((await r.json()) || {}).erro || ""; }catch(e){}
      console.warn("[ras-offline] servidor recusou", r.status, erro);
      avisar("O servidor recusou uma alteração" + (erro ? " (" + erro + ")" : "") + ".");
      return true;
    }catch(e){ return false; }
    finally{ if(t) clearTimeout(t); }
  }
  async function mandar(dados){
    const url = endpoint(); if(!url) return false;
    const tok = tokenSessao(); if(!tok) return false;   // sem sessão: fica na fila
    if(await modoNovo(tok)) return mandarWorker(dados, tok);
    const qs = Object.entries(Object.assign({}, dados, { token: tok }))
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v ?? "")}`).join("&");
    const ctl = (typeof AbortController !== "undefined") ? new AbortController() : null;
    const t = ctl ? setTimeout(() => ctl.abort(), TEMPO_MAX) : 0;
    try{
      /* no-cors: a resposta é opaca, não dá pra ler. Mas o fetch só RESOLVE se
         o pedido chegou ao servidor e voltou; sem rede ele REJEITA — é esse o
         sinal que separa "enviado" de "ficar na fila". */
      await fetch(`${url}?${qs}`, { method:"GET", mode:"no-cors", cache:"no-store", signal: ctl ? ctl.signal : undefined });
      return true;
    }catch(e){ return false; }
    finally{ if(t) clearTimeout(t); }
  }

  let _drenando = false;
  async function drenar(){
    if(_drenando || !endpoint()) return;
    if(!pendentes()) { pintar(); return; }
    if(navigator.onLine === false){ pintar(); return; }
    if(!tokenSessao()){                            // sem sessão: no endereço novo pega pelo crachá;
      if(!(await buscarSessao())){ pintar(); return; }   // senão espera o login (ver "storage")
      if(_drenando) return;                        // outra chamada começou enquanto esperava
    }
    _drenando = true; pintar();
    const rodar = async () => {
      for(let voltas = 0; voltas < 500; voltas++){
        const prox = ler().find(o => !o.enviado);
        if(!prox) break;
        const ok = await mandar(prox.dados);
        if(!ok) break;                         // rede caiu: para e tenta depois
        const sid = (ok && typeof ok === "object" && ok.id && /^create/.test((prox.dados || {}).action || "")) ? String(ok.id) : "";
        mexer(a => {
          const o = a.find(x => x.opId === prox.opId); if(!o) return;
          o.enviado = Date.now();
          if(ok && typeof ok === "object" && ok.ok) o.peloServidor = true;   // gravado no banco/Notion pelo Worker
          if(sid && o.localId){
            o.servidorId = sid;                  // 13/12: editar/apagar depois do envio vão para este id
            a.forEach(x => { if(!x.enviado && x.dados && x.dados.id === o.localId) x.dados.id = sid; });
          }
        });
        pintar();
      }
    };
    try{
      /* Duas abas da mesma RAS abertas: só uma envia de cada vez. */
      if(navigator.locks && navigator.locks.request){
        await navigator.locks.request(CHAVE, { ifAvailable:true }, lock => lock ? rodar() : null);
      } else {
        await rodar();
      }
    } finally {
      _drenando = false; pintar();
    }
  }

  function pendentes(){ return ler().filter(o => !o.enviado).length; }

  /* ---------------- reaplicar por cima dos dados publicados ----------------
   * Chamado no boot(), logo depois de ler o dist/. Devolve as listas já com
   * as alterações deste aparelho. */
  function aplicar(opts){
    let ativ  = Array.isArray(opts.ativ)  ? opts.ativ  : null;
    let obras = Array.isArray(opts.obras) ? opts.obras : null;
    const gerado = msDe(opts.geradoEm);
    const agora = Date.now();

    /* limpa o que o arquivo publicado já contém. Lido do banco: o que o Worker aceitou já está lá (a gravação no
       banco é na hora), então a cópia local sai — senão a criação aparecia duas vezes depois que a fila cria a
       página no Notion (id novo do Notion na lista, id local-<uuid> na cópia). */
    const doBanco = _doBanco;
    const ops = mexer(a => {
      for(let i = a.length - 1; i >= 0; i--){
        const o = a[i];
        if(!o.enviado) continue;
        if(doBanco && o.peloServidor){ a.splice(i, 1); continue; }
        const publicado = gerado && gerado >= o.enviado + MARGEM;
        const velho = agora - o.enviado > VIDA_MAX;
        if(publicado || velho) a.splice(i, 1);
      }
      return a.slice();
    });

    if(obras) _idsObras = new Set(obras.map(x => x && x.id).filter(Boolean));
    const mesmoId = (a, b) => String(a || "").replace(/-/g, "") === String(b || "").replace(/-/g, "");
    ops.sort((x, y) => x.ts - y.ts).forEach(o => {
      const d = o.dados || {};
      switch(d.action){
        case "create":
          if(d.ras) return;                    // enviada para OUTRA RAS: não aparece aqui
          if(ativ && o.item && o.localId && !ativ.some(x => x.id === o.localId || (o.servidorId && mesmoId(x.id, o.servidorId))))
            ativ.push(Object.assign({}, o.item, { id:o.servidorId || o.localId }));
          return;
        case "create_obra":
          if(obras && o.item && o.localId && !obras.some(x => x.id === o.localId || (o.servidorId && mesmoId(x.id, o.servidorId)))){
            obras.push(Object.assign({}, o.item, { id:o.servidorId || o.localId }));
            if(_idsObras) _idsObras.add(o.servidorId || o.localId);
          }
          return;
        case "update":      { const x = ativ  && ativ.find(y => y.id === d.id);  if(x) x[d.field] = d.value; return; }
        case "update_obra": { const x = obras && obras.find(y => y.id === d.id); if(x) x[d.field] = d.value; return; }
        case "delete":      if(ativ)  ativ  = ativ.filter(y => y.id !== d.id);  return;
        case "delete_obra": if(obras) obras = obras.filter(y => y.id !== d.id); return;
      }
    });
    pintar();
    return { ativ: ativ || opts.ativ, obras: obras || opts.obras };
  }

  /* ---------------- itens criados neste aparelho ("local-...") ----------------
   * Uma atividade criada aqui só ganha o ID do Notion no próximo build. Até lá:
   *  - se a criação AINDA está na fila, editar/excluir mexe direto nela (a
   *    atividade já nasce certa no Notion, ou nem nasce);
   *  - se já foi enviada, não existe como editar pelo ID — a tela avisa. */
  function acharCriacao(a, localId){ return a.find(o => o.localId === localId || (o.servidorId && o.servidorId === localId)); }

  /* 13/12 — com o servidor novo, a criação enviada já tem id no banco (local-<uuid> até a fila criar no Notion,
     ou o id do Notion no caminho direto). Esse id aceita edição e exclusão na hora, então a tela não precisa
     esperar a próxima atualização: estado() devolve "servidor" e editar/apagar viram pedidos normais com ele. */
  let _idsObras = null, _doBanco = false;
  const ID_SERVIDOR = /^local-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  function idServidor(o, id){
    if(o && o.enviado && o.servidorId) return o.servidorId;
    if(!o && ID_SERVIDOR.test(String(id || ""))) return String(id);   // criado no banco (outro aparelho ou já limpo daqui)
    return "";
  }
  function ehObra(o, id){
    if(o) return o.dados && o.dados.action === "create_obra";
    return !!(_idsObras && _idsObras.has(id));
  }
  function estado(localId){
    const o = acharCriacao(ler(), localId);
    if(idServidor(o, localId)) return "servidor";
    if(!o) return null;
    return o.enviado ? "enviado" : "pendente";
  }
  function editarCriacao(localId, field, value){
    const o0 = acharCriacao(ler(), localId), sid = idServidor(o0, localId);
    if(sid){
      mexer(a => { const o = acharCriacao(a, localId); if(o && o.item) o.item[field] = value; });
      enviar({ action: ehObra(o0, localId) ? "update_obra" : "update", id: sid, field, value });
      return true;
    }
    return mexer(a => {
      const o = acharCriacao(a, localId);
      if(!o || o.enviado) return false;
      const chave = (o.dados.action === "create" && field === "nome") ? "atividade" : field;
      o.dados[chave] = value;
      if(o.item) o.item[field] = value;
      return true;
    });
  }
  function cancelarCriacao(localId){
    const o0 = acharCriacao(ler(), localId), sid = idServidor(o0, localId);
    if(sid){
      const obra = ehObra(o0, localId);
      mexer(a => { const i = a.findIndex(o => o === o0 || (o0 && o.opId === o0.opId)); if(i >= 0) a.splice(i, 1); });
      enviar({ action: obra ? "delete_obra" : "delete", id: sid });
      return true;
    }
    const ok = mexer(a => {
      const i = a.findIndex(o => o.localId === localId && !o.enviado);
      if(i < 0) return false;
      a.splice(i, 1);
      return true;
    });
    pintar();
    return ok;
  }

  /* ---------------- faixa de status (canto inferior esquerdo) ---------------- */
  let _el = null, _okT = 0, _tinha = 0;
  function el(){
    if(_el || !document.body) return _el;
    const st = document.createElement("style");
    st.textContent =
      ".rasoff{position:fixed;left:14px;bottom:14px;z-index:9999;display:none;align-items:center;gap:10px;" +
      "max-width:calc(100vw - 28px);padding:9px 14px;border-radius:12px;font:600 12.5px/1.35 Inter,-apple-system,'Segoe UI',Roboto,sans-serif;" +
      "box-shadow:0 4px 16px rgba(0,0,0,.22);color:#fff;background:#2A285F}" +
      ".rasoff.off{background:#9B1C1C}.rasoff.env{background:#1B5173}.rasoff.ok{background:#2F6B3B}" +
      ".rasoff b{font-weight:800}.rasoff .dot{width:9px;height:9px;border-radius:50%;background:currentColor;flex:none;opacity:.9}" +
      ".rasoff button{appearance:none;border:1px solid rgba(255,255,255,.55);background:transparent;color:#fff;" +
      "font:inherit;padding:3px 9px;border-radius:8px;cursor:pointer}";
    document.head.appendChild(st);
    _el = document.createElement("div");
    _el.className = "rasoff";
    document.body.appendChild(_el);
    return _el;
  }
  function pintar(){
    const e = el(); if(!e) return;
    const n = pendentes();
    const off = navigator.onLine === false;
    const plural = n === 1 ? "alteração" : "alterações";
    if(off){
      e.className = "rasoff off";
      e.innerHTML = n
        ? `<span class="dot"></span><span><b>Sem internet</b> · ${n} ${plural} guardada${n===1?"":"s"} neste aparelho — envio automático quando a conexão voltar</span>`
        : `<span class="dot"></span><span><b>Sem internet</b> · pode continuar preenchendo: fica guardado neste aparelho</span>`;
      e.style.display = "flex";
    } else if(n && !tokenSessao()){
      e.className = "rasoff off";
      e.innerHTML = `<span class="dot"></span><span><b>Entre no portal</b> para enviar ${n} ${plural} ao Notion — ` +
                    `guardada${n===1?"":"s"} neste aparelho. Marque “Manter conectado”.</span>` +
                    `<a href="${LOGIN_PORTAL}" target="_blank" style="color:#fff;font-weight:800">entrar</a>`;
      e.style.display = "flex";
    } else if(n){
      e.className = "rasoff env";
      e.innerHTML = `<span class="dot"></span><span>${_drenando ? "Enviando" : "Aguardando envio de"} <b>${n}</b> ${plural} ao Notion…</span>` +
                    (_drenando ? "" : `<button type="button" onclick="RasOffline.drenar()">enviar agora</button>`);
      e.style.display = "flex";
    } else if(_tinha){
      e.className = "rasoff ok";
      e.innerHTML = `<span class="dot"></span><span>Tudo enviado ao Notion ✓</span>`;
      e.style.display = "flex";
      clearTimeout(_okT); _okT = setTimeout(() => { if(!pendentes() && navigator.onLine !== false) e.style.display = "none"; }, 3500);
    } else {
      e.style.display = "none";
    }
    _tinha = n;
  }

  /* Texto para os avisos da página ("... no Notion." vs guardado no aparelho) */
  function onde(){
    if(navigator.onLine === false) return " — guardada neste aparelho; vai para o Notion quando a internet voltar.";
    if(!tokenSessao()) return " — guardada neste aparelho; entre no portal para enviar ao Notion.";
    return " no Notion.";
  }

  /* ---------------- gatilhos ---------------- */
  function tentar(){ if(pendentes()) drenar(); else pintar(); }
  window.addEventListener("online",  () => { pintar(); drenar(); });
  window.addEventListener("offline", pintar);
  window.addEventListener("load",    tentar);
  document.addEventListener("visibilitychange", () => { if(!document.hidden) tentar(); });
  /* Outra aba da mesma RAS mexeu na fila: atualiza a faixa desta */
  window.addEventListener("storage", ev => {
    if(ev.key === CHAVE) pintar();
    if(ev.key === SESSAO) tentar();            // entrou no portal em outra aba: manda o que esperava
  });
  setInterval(tentar, INTERVALO);
  if(!tokenSessao()) buscarSessao().then(ok => { if(ok) tentar(); });   // já ao abrir, no endereço novo
  if(document.readyState !== "loading") setTimeout(tentar, 0);
  else document.addEventListener("DOMContentLoaded", tentar);

  /* ---------------- service worker: abre o site sem internet ---------------- */
  if("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")){
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("sw.js").catch(e => console.warn("[ras-offline] sw.js não registrou", e));
    });
  }

  /* ---------------- AO VIVO (15/12/2026) ----------------
     Pedido do Morais: na reunião da RAS uma pessoa mostra na TV e as outras ficam com o PC aberto; toda tela tem de
     mostrar na hora o que alguém acrescentou ou mudou. O Worker, depois de gravar, avisa pelo Realtime do Supabase
     (canal "portal", evento "mudou", {tela:"ras", ras:<chave>, quem}); o aviso não leva dado nenhum. Ao receber, a
     tela relê os dados do banco (com login, pelo caminho de sempre) e redesenha sem recarregar a página, mantendo a
     semana escolhida e a rolagem. Se a pessoa estiver digitando, com uma janela aberta ou com envio pendente, espera
     terminar. Reserva: relê também a cada 2 min com a aba visível (pega o que for mudado direto no Notion). Fora do
     endereço novo, sem o banco ou sem o Realtime: tudo como antes. A página fornece window.rasAoVivoRecarregar. */
  const AO_VIVO_RESERVA = 2 * 60 * 1000;
  let _avTimer = 0, _avUltima = Date.now();
  function editando(){
    const ae = document.activeElement;
    if(ae && (/^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName) || ae.isContentEditable) && ae.id !== "week") return true;
    return !!document.querySelector(".modal.open");
  }
  function aoVivoAgendar(espera){
    clearTimeout(_avTimer);
    _avTimer = setTimeout(aoVivoRodar, espera == null ? 600 : espera);
  }
  async function aoVivoRodar(){
    if(typeof window.rasAoVivoRecarregar !== "function") return;
    if(document.hidden) return;                                   // volta a olhar ao ficar visível
    if(editando() || pendentes() || _drenando){ aoVivoAgendar(2000); return; }
    _avUltima = Date.now();
    try{ await window.rasAoVivoRecarregar(); }catch(e){ console.warn("[ras-offline] ao vivo: releitura falhou", e && e.message); }
  }
  async function aoVivoIniciar(){
    if(location.hostname !== HOST_NOVO || !chaveRas()) return;
    let tok = tokenSessao();
    if(!tok && await buscarSessao()) tok = tokenSessao();
    if(!tok || !(await modoNovo(tok))) return;
    setInterval(() => { if(!document.hidden && Date.now() - _avUltima >= AO_VIVO_RESERVA) aoVivoAgendar(0); }, 30000);
    document.addEventListener("visibilitychange", () => { if(!document.hidden && Date.now() - _avUltima >= 30000) aoVivoAgendar(300); });
    let cfg = null;
    try{ cfg = JSON.parse(sessionStorage.getItem("morais_aovivo") || "null"); }catch(e){}
    if(!cfg){
      try{
        const r = await fetch("/api/acao/aoVivoConfig", { method:"POST", headers:{ "X-Sessao": tok, "Content-Type":"application/json" },
                                                         body:"{}", credentials:"same-origin", cache:"no-store" });
        const j = r.ok ? await r.json() : null;
        if(j && j.ok && j.url && j.anon) cfg = { url:j.url, anon:j.anon, canal:j.canal || "portal" };
      }catch(e){}
      if(!cfg) return;                                            // sem Realtime: fica a releitura de reserva
      try{ sessionStorage.setItem("morais_aovivo", JSON.stringify(cfg)); }catch(e){}
    }
    await new Promise((ok, err) => {
      if(window.supabase && window.supabase.createClient) return ok();
      const sc = document.createElement("script");
      sc.src = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/dist/umd/supabase.min.js";
      sc.onload = ok; sc.onerror = err; document.head.appendChild(sc);
    }).catch(() => null);
    if(!(window.supabase && window.supabase.createClient)) return;
    const sb = window.supabase.createClient(cfg.url, cfg.anon, { auth:{ persistSession:false, autoRefreshToken:false } });
    sb.channel(cfg.canal).on("broadcast", { event:"mudou" }, msg => {
      const d = (msg && msg.payload) || {};
      if(d.tela === "ras" && d.ras === chaveRas()) aoVivoAgendar();
    }).subscribe(st => { if(st === "SUBSCRIBED") aoVivoAgendar(0); });   // (re)conectou: pode ter perdido aviso
    window._rasAoVivo = sb;
  }
  window.addEventListener("load", () => setTimeout(aoVivoIniciar, 1500));

  window.RasOffline = { enviar, drenar, aplicar, estado, editarCriacao, cancelarCriacao, pendentes, onde,
                        temSessao: () => !!tokenSessao(), lerDados, aoVivoAgendar };
})();
