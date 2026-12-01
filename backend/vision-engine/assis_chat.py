"""Chat do Assis: criação de formulário conversando, com memória de sessão no MongoDB.

Cada turno faz duas chamadas ao mesmo modelo do Vision Engine:
1. extração (JSON) -> operações aplicadas deterministicamente ao rascunho (assis_draft);
2. resposta do Assis em streaming (SSE), baseada no rascunho já atualizado.
"""
import json
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Iterator, List, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from json_repair import repair_json
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from anexos import preparar_anexo
from assis_draft import (
    Draft,
    OpResult,
    aplicar_ops,
    contar_perguntas,
    draft_para_prompt,
    draft_para_secoes_persistencia,
    validar_para_finalizar,
)
from assis_prompts import PROMPT_EXTRACAO, PROMPT_EXTRACAO_ANEXO, PROMPT_RESPOSTA, SAUDACAO
from form_persistence import persistir_formulario
from recursos import MODELO, client, db

router = APIRouter(prefix="/assis-chat", tags=["Assis Chat"])

colecao = db["assis_chat_sessions"]

DIAS_EXPIRACAO = 7
JANELA_HISTORICO = 10  # mensagens recentes enviadas ao modelo; o rascunho é a memória longa
TEMPO_MAX_TURNO = timedelta(minutes=5)
MAX_ANEXO_BYTES = 15 * 1024 * 1024
TIPOS_ANEXO = ("image/", "application/pdf")

OPCOES_EXTRACAO = {"temperature": 0.1, "top_p": 0.9, "repeat_penalty": 1.1, "num_predict": 1536, "num_ctx": 8192}
OPCOES_RESPOSTA = {"temperature": 0.4, "top_p": 0.9, "repeat_penalty": 1.1, "num_predict": 400, "num_ctx": 8192}


def garantir_indices() -> None:
    """TTL: sessões sem atividade por DIAS_EXPIRACAO dias são removidas pelo MongoDB."""
    try:
        colecao.create_index("atualizado_em", expireAfterSeconds=DIAS_EXPIRACAO * 86400)
    except Exception:
        pass  # banco indisponível no startup não deve impedir o restante do serviço


# ==============================================================================
# SESSÃO
# ==============================================================================
def _agora() -> datetime:
    return datetime.utcnow()


def _mensagem(role: str, content: str, **extra) -> Dict[str, Any]:
    return {"id": uuid.uuid4().hex[:12], "role": role, "content": content, "criado_em": _agora(), **extra}


def _carregar(id_sessao: str) -> Dict[str, Any]:
    sessao = colecao.find_one({"_id": id_sessao})
    if not sessao:
        raise HTTPException(status_code=404, detail="Sessão não encontrada ou expirada.")
    return sessao


def _draft(sessao: Dict[str, Any]) -> Draft:
    return Draft.model_validate(sessao.get("draft") or {})


def _stage(sessao: Dict[str, Any], draft: Optional[Draft] = None) -> str:
    draft = draft or _draft(sessao)
    if sessao.get("form_id"):
        return "finalized"
    if not draft.form_name:
        return "naming"
    if draft.ready:
        return "reviewing"
    return "collecting"


def _iso(valor: Any) -> Any:
    return valor.isoformat() + "Z" if isinstance(valor, datetime) else valor


def _serializar(sessao: Dict[str, Any]) -> Dict[str, Any]:
    draft = _draft(sessao)
    problemas = validar_para_finalizar(draft)
    return {
        "id_sessao": sessao["_id"],
        "stage": _stage(sessao, draft),
        "draft": draft.model_dump(),
        "mensagens": [{**m, "criado_em": _iso(m.get("criado_em"))} for m in sessao.get("mensagens", [])],
        "pendentes": [{**p, "criado_em": _iso(p.get("criado_em"))} for p in sessao.get("pendentes", [])],
        "pode_finalizar": not problemas and not sessao.get("form_id"),
        "problemas": problemas,
        "form_id": sessao.get("form_id"),
    }


def _reservar(id_sessao: str) -> Dict[str, Any]:
    """Marca a sessão como ocupada (um turno por vez). A reserva expira sozinha."""
    agora = _agora()
    sessao = colecao.find_one_and_update(
        {"_id": id_sessao, "$or": [{"ocupado_ate": None}, {"ocupado_ate": {"$lt": agora}}]},
        {"$set": {"ocupado_ate": agora + TEMPO_MAX_TURNO}},
        return_document=ReturnDocument.AFTER,
    )
    if sessao is None:
        _carregar(id_sessao)  # 404 se não existir
        raise HTTPException(status_code=409, detail="O Assis ainda está respondendo a mensagem anterior.")
    if sessao.get("form_id"):
        _liberar(id_sessao)
        raise HTTPException(status_code=409, detail="Este formulário já foi criado.")
    return sessao


def _liberar(id_sessao: str, **campos) -> None:
    colecao.update_one({"_id": id_sessao}, {"$set": {"ocupado_ate": None, "atualizado_em": _agora(), **campos}})


# ==============================================================================
# LLM
# ==============================================================================
def _historico_texto(mensagens: List[Dict[str, Any]]) -> str:
    linhas = []
    for m in mensagens[-JANELA_HISTORICO:]:
        autor = "Assis" if m["role"] == "assistant" else "Usuário"
        linhas.append(f"{autor}: {m['content']}")
    return "\n".join(linhas) or "(início da conversa)"


def _parse_ops(texto: str) -> List[Dict[str, Any]]:
    match = re.search(r"\{.*\}", texto or "", re.DOTALL)
    bruto = match.group(0) if match else (texto or "")
    try:
        dados = json.loads(bruto)
    except json.JSONDecodeError:
        dados = json.loads(repair_json(bruto) or "{}")
    if isinstance(dados, list):
        return [o for o in dados if isinstance(o, dict)]
    ops = dados.get("ops") if isinstance(dados, dict) else None
    return [o for o in ops if isinstance(o, dict)] if isinstance(ops, list) else []


def _extrair_ops(draft: Draft, stage: str, historico: List[Dict[str, Any]], texto: str) -> List[Dict[str, Any]]:
    sistema = PROMPT_EXTRACAO.format(stage=stage, draft=draft_para_prompt(draft))
    usuario = f"Conversa recente:\n{_historico_texto(historico)}\n\nNova mensagem do usuário: {texto}"
    resposta = client.chat(
        model=MODELO,
        format="json",
        options=OPCOES_EXTRACAO,
        messages=[{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
    )
    return _parse_ops(resposta["message"]["content"])


def _extrair_ops_anexo(draft: Draft, texto: str, imagens: List[str], texto_anexo: str) -> List[Dict[str, Any]]:
    mensagem: Dict[str, Any] = {
        "role": "user",
        "content": f"Instrução do usuário: {texto or '(nenhuma)'}{texto_anexo}",
    }
    if imagens:
        mensagem["images"] = imagens
    resposta = client.chat(
        model=MODELO,
        format="json",
        options={**OPCOES_EXTRACAO, "num_predict": 2048},
        messages=[{"role": "system", "content": PROMPT_EXTRACAO_ANEXO.format(draft=draft_para_prompt(draft))}, mensagem],
    )
    return _parse_ops(resposta["message"]["content"])


def _descrever_turno(resultados: List[OpResult], pendente: Optional[Dict[str, Any]], aviso: str = "") -> str:
    linhas = []
    for r in resultados:
        estado = "APLICADO" if r.ok else "REJEITADO"
        linhas.append(f"- {estado}: {r.op} {r.detalhe}".rstrip())
    if pendente:
        n = sum(1 for o in pendente["ops"] if o.get("op") == "add_question")
        linhas.append(f"- PENDENTES do anexo '{pendente['origem']}': {n} pergunta(s) aguardando o usuário aceitar.")
    if aviso:
        linhas.append(f"- AVISO: {aviso}")
    return "\n".join(linhas) or "- Nenhuma alteração no rascunho."


def _sse(evento: str, dados: Any) -> str:
    return f"event: {evento}\ndata: {json.dumps(dados, ensure_ascii=False, default=str)}\n\n"


# ==============================================================================
# TURNO (streaming)
# ==============================================================================
def _executar_turno(
    sessao: Dict[str, Any],
    texto: str,
    anexo: Optional[Dict[str, Any]],
) -> Iterator[str]:
    id_sessao = sessao["_id"]
    historico = sessao.get("mensagens", [])
    draft = _draft(sessao)
    stage = _stage(sessao, draft)
    pendentes = sessao.get("pendentes", [])
    resultados: List[OpResult] = []
    novo_pendente = None
    aviso = ""

    mensagem_usuario = _mensagem("user", texto, **({"anexo": {"nome": anexo["nome"], "tipo": anexo["tipo"]}} if anexo else {}))
    colecao.update_one({"_id": id_sessao}, {"$push": {"mensagens": mensagem_usuario}})
    yield _sse("user_message", {**mensagem_usuario, "criado_em": _iso(mensagem_usuario["criado_em"])})

    resposta_final = ""
    try:
        # 1) Extração: anexo vira lote PENDENTE (humano revisa); texto vira operações diretas
        if anexo:
            yield _sse("status", {"mensagem": "Analisando o anexo…"})
            try:
                imagens, texto_anexo = preparar_anexo(anexo["conteudo"], anexo["nome"])
            except Exception:
                imagens, texto_anexo = [], ""
            if not imagens and not texto_anexo:
                ops, aviso = [], "não consegui ler o conteúdo do arquivo (PDF escaneado ou corrompido?); peça uma foto do formulário"
            else:
                ops = _extrair_ops_anexo(draft, texto, imagens, texto_anexo)
            # Nome sugerido pelo documento só vale se o usuário ainda não deu um
            if draft.form_name:
                ops = [o for o in ops if o.get("op") != "set_form_name"]
            # Pré-filtro: descarta o que já existe/é inválido, sem alterar o rascunho
            _, simulacao = aplicar_ops(draft, ops)
            validas = [o for o, r in zip(ops, simulacao) if r.ok]
            if validas:
                novo_pendente = {"id": uuid.uuid4().hex[:10], "origem": anexo["nome"], "ops": validas, "criado_em": _agora()}
                pendentes = [*pendentes, novo_pendente]
            elif not aviso:
                aviso = "não encontrei campos novos no anexo"
        elif texto.strip():
            yield _sse("status", {"mensagem": "Entendendo sua mensagem…"})
            try:
                ops = _extrair_ops(draft, stage, historico, texto)
            except Exception as exc:
                ops, aviso = [], f"falha ao interpretar a mensagem ({exc.__class__.__name__})"
            # Rede de segurança: na etapa de nome, uma resposta curta é o próprio nome
            if stage == "naming" and not any(o.get("op") == "set_form_name" for o in ops) and 3 <= len(texto.strip()) <= 120:
                ops = [{"op": "set_form_name", "name": texto.strip()}, *ops]
            draft, resultados = aplicar_ops(draft, ops)

        stage = "finalized" if sessao.get("form_id") else _stage({"draft": draft.model_dump()}, draft)
        yield _sse("ops", {
            "resultados": [r.model_dump() for r in resultados],
            "pendente": {**novo_pendente, "criado_em": _iso(novo_pendente["criado_em"])} if novo_pendente else None,
        })
        yield _sse("draft", {"draft": draft.model_dump(), "stage": stage, "problemas": validar_para_finalizar(draft)})

        # 2) Resposta do Assis em streaming
        sistema = PROMPT_RESPOSTA.format(
            stage=stage,
            draft=draft_para_prompt(draft),
            turno=_descrever_turno(resultados, novo_pendente, aviso),
        )
        mensagens_llm = [{"role": "system", "content": sistema}]
        for m in historico[-JANELA_HISTORICO:]:
            mensagens_llm.append({"role": m["role"], "content": m["content"]})
        mensagens_llm.append({"role": "user", "content": texto or f"(enviou o anexo {anexo['nome'] if anexo else ''})"})

        for parte in client.chat(model=MODELO, messages=mensagens_llm, options=OPCOES_RESPOSTA, stream=True):
            pedaco = (parte.get("message") or {}).get("content", "")
            if pedaco:
                resposta_final += pedaco
                yield _sse("token", {"text": pedaco})
    except Exception as exc:
        yield _sse("error", {"mensagem": f"O Assis não conseguiu responder: {exc}"})
        if not resposta_final:
            resposta_final = "Desculpe, tive um problema para responder. Pode repetir?"

    mensagem_assis = _mensagem("assistant", resposta_final.strip(), **({"pendente_id": novo_pendente["id"]} if novo_pendente else {}))
    _liberar(id_sessao, draft=draft.model_dump(), pendentes=pendentes)
    colecao.update_one({"_id": id_sessao}, {"$push": {"mensagens": mensagem_assis}})
    yield _sse("done", {**mensagem_assis, "criado_em": _iso(mensagem_assis["criado_em"])})


def _stream_com_liberacao(sessao: Dict[str, Any], texto: str, anexo: Optional[Dict[str, Any]]) -> Iterator[str]:
    try:
        yield from _executar_turno(sessao, texto, anexo)
    finally:
        # Garante a liberação se o cliente desconectar no meio do turno
        colecao.update_one({"_id": sessao["_id"], "ocupado_ate": {"$ne": None}}, {"$set": {"ocupado_ate": None}})


# ==============================================================================
# ENDPOINTS
# ==============================================================================
class PendenteAcao(BaseModel):
    acao: Literal["aceitar", "descartar"]
    indices: Optional[List[int]] = Field(default=None, description="Índices das operações a aceitar; vazio = todas")


class DraftPatch(BaseModel):
    ops: List[Dict[str, Any]]


@router.post("/sessions", summary="Inicia uma conversa com o Assis")
def criar_sessao():
    agora = _agora()
    sessao = {
        "_id": str(uuid.uuid4()),
        "draft": Draft().model_dump(),
        "pendentes": [],
        "mensagens": [_mensagem("assistant", SAUDACAO)],
        "form_id": None,
        "ocupado_ate": None,
        "modelo": MODELO,
        "criado_em": agora,
        "atualizado_em": agora,
    }
    colecao.insert_one(sessao)
    return _serializar(sessao)


@router.get("/sessions/{id_sessao}", summary="Retoma uma conversa (mensagens, rascunho e pendências)")
def obter_sessao(id_sessao: str):
    return _serializar(_carregar(id_sessao))


@router.delete("/sessions/{id_sessao}", summary="Descarta a conversa")
def descartar_sessao(id_sessao: str):
    colecao.delete_one({"_id": id_sessao})
    return {"ok": True}


@router.post("/sessions/{id_sessao}/mensagens", summary="Envia uma mensagem (texto e/ou anexo); resposta em SSE")
async def enviar_mensagem(
    id_sessao: str,
    texto: str = Form(""),
    arquivo: Optional[UploadFile] = File(None),
):
    texto = (texto or "").strip()
    anexo = None
    if arquivo and arquivo.filename:
        tipo = arquivo.content_type or ""
        if not tipo.startswith(TIPOS_ANEXO):
            raise HTTPException(status_code=415, detail="Envie uma imagem ou um PDF.")
        conteudo = await arquivo.read()
        if len(conteudo) > MAX_ANEXO_BYTES:
            raise HTTPException(status_code=413, detail="Arquivo muito grande (máx. 15 MB).")
        anexo = {"nome": arquivo.filename, "tipo": tipo, "conteudo": conteudo}
    if not texto and not anexo:
        raise HTTPException(status_code=422, detail="Envie um texto ou um anexo.")

    sessao = _reservar(id_sessao)
    return StreamingResponse(
        _stream_com_liberacao(sessao, texto, anexo),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{id_sessao}/pendentes/{pendente_id}", summary="Aceita ou descarta perguntas sugeridas a partir de um anexo")
def resolver_pendente(id_sessao: str, pendente_id: str, corpo: PendenteAcao):
    sessao = _reservar(id_sessao)
    try:
        pendentes = sessao.get("pendentes", [])
        lote = next((p for p in pendentes if p["id"] == pendente_id), None)
        if not lote:
            raise HTTPException(status_code=404, detail="Sugestões não encontradas.")
        restantes = [p for p in pendentes if p["id"] != pendente_id]
        draft = _draft(sessao)

        if corpo.acao == "descartar":
            texto = f"Tudo bem, descartei as sugestões do arquivo {lote['origem']}. Qual a próxima pergunta?"
            resultados: List[OpResult] = []
        else:
            escolhidas = lote["ops"] if not corpo.indices else [lote["ops"][i] for i in corpo.indices if 0 <= i < len(lote["ops"])]
            draft, resultados = aplicar_ops(draft, escolhidas)
            aplicadas = sum(1 for r in resultados if r.ok and r.op == "add_question")
            ignoradas = sum(1 for r in resultados if not r.ok)
            texto = f"Pronto! Adicionei {aplicadas} pergunta(s) do arquivo {lote['origem']}."
            if ignoradas:
                texto += f" {ignoradas} item(ns) foram ignorados por já existirem ou estarem incompletos."
            texto += " Quer ajustar algo ou adicionar mais perguntas?"

        mensagem = _mensagem("assistant", texto)
        _liberar(id_sessao, draft=draft.model_dump(), pendentes=restantes)
        colecao.update_one({"_id": id_sessao}, {"$push": {"mensagens": mensagem}})
    except Exception:
        _liberar(id_sessao)
        raise
    return {"sessao": _serializar(_carregar(id_sessao)), "resultados": [r.model_dump() for r in resultados]}


@router.patch("/sessions/{id_sessao}/draft", summary="Edição direta do rascunho (painel de pré-visualização)")
def editar_draft(id_sessao: str, corpo: DraftPatch):
    sessao = _reservar(id_sessao)
    try:
        draft, resultados = aplicar_ops(_draft(sessao), corpo.ops)
        _liberar(id_sessao, draft=draft.model_dump())
    except Exception:
        _liberar(id_sessao)
        raise
    return {"sessao": _serializar(_carregar(id_sessao)), "resultados": [r.model_dump() for r in resultados]}


@router.post("/sessions/{id_sessao}/finalizar", summary="Valida o rascunho e cria o formulário")
def finalizar(id_sessao: str):
    sessao = _reservar(id_sessao)
    try:
        draft = _draft(sessao)
        problemas = validar_para_finalizar(draft)
        if problemas:
            raise HTTPException(status_code=422, detail={"problemas": problemas})

        form_id = str(uuid.uuid4())
        persistir_formulario(
            db,
            form_id=form_id,
            nome=draft.form_name,
            secoes=draft_para_secoes_persistencia(draft, form_id.replace("-", "")[:8]),
            origem=f"Assis Chat ({MODELO})",
        )
        n = contar_perguntas(draft)
        mensagem = _mensagem("assistant", f"Formulário \"{draft.form_name}\" criado com {n} pergunta(s). Obrigado!")
        _liberar(id_sessao, form_id=form_id)
        colecao.update_one({"_id": id_sessao}, {"$push": {"mensagens": mensagem}})
    except Exception:
        _liberar(id_sessao)
        raise
    return {"form_id": form_id, "sessao": _serializar(_carregar(id_sessao))}
