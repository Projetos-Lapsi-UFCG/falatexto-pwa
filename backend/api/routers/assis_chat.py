"""Proxy para o chat do Assis no Vision Engine (criação de formulário conversando)."""
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from ..config import VISION_ENGINE_URL
from ..models.assis_chat import (
    AssisChatDraftPatchIn,
    AssisChatFinalizarOut,
    AssisChatPendenteIn,
    AssisChatResultadoOut,
    AssisChatSessaoOut,
)
from .vision import VISION_ENGINE_TIMEOUT, VISION_INDISPONIVEL, validar_token_bearer

router = APIRouter(prefix="/assis-chat", tags=["assis-chat"])

BASE = "/api/v1/assis-chat/sessions"
ERROS = {404: {"description": "Sessão não encontrada ou expirada"}, 503: {"description": VISION_INDISPONIVEL}}


def _detalhe(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail", response.text)
    except ValueError:
        return response.text


async def _proxy(metodo: str, caminho: str, token: str, json: Optional[Dict[str, Any]] = None):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=VISION_ENGINE_TIMEOUT) as client_http:
        try:
            response = await client_http.request(metodo, f"{VISION_ENGINE_URL}{caminho}", headers=headers, json=json)
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail=f"{VISION_INDISPONIVEL}: {exc}") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=_detalhe(response))
    return response.json()


@router.post("/sessions", response_model=AssisChatSessaoOut, summary="Inicia uma conversa com o Assis",
             responses={503: ERROS[503]})
async def criar_sessao(token: str = Depends(validar_token_bearer)):
    return await _proxy("POST", BASE, token)


@router.get("/sessions/{id_sessao}", response_model=AssisChatSessaoOut, summary="Retoma uma conversa", responses=ERROS)
async def obter_sessao(id_sessao: str, token: str = Depends(validar_token_bearer)):
    return await _proxy("GET", f"{BASE}/{id_sessao}", token)


@router.delete("/sessions/{id_sessao}", summary="Descarta a conversa", responses={503: ERROS[503]})
async def descartar_sessao(id_sessao: str, token: str = Depends(validar_token_bearer)):
    return await _proxy("DELETE", f"{BASE}/{id_sessao}", token)


@router.post(
    "/sessions/{id_sessao}/mensagens",
    summary="Envia uma mensagem (texto e/ou imagem/PDF); resposta em streaming (SSE)",
    description=(
        "Eventos: `user_message`, `status`, `ops`, `draft`, `token` (texto parcial do Assis), "
        "`error` e `done` (mensagem final do Assis)."
    ),
    responses={**ERROS, 409: {"description": "Turno anterior ainda em andamento ou formulário já criado"}},
)
async def enviar_mensagem(
    id_sessao: str,
    texto: str = Form(""),
    arquivo: Optional[UploadFile] = File(None),
    token: str = Depends(validar_token_bearer),
):
    arquivos = {}
    if arquivo and arquivo.filename:
        arquivos = {"arquivo": (arquivo.filename, await arquivo.read(), arquivo.content_type)}

    client_http = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10.0))
    requisicao = client_http.build_request(
        "POST",
        f"{VISION_ENGINE_URL}{BASE}/{id_sessao}/mensagens",
        data={"texto": texto},
        files=arquivos or None,
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        response = await client_http.send(requisicao, stream=True)
    except httpx.RequestError as exc:
        await client_http.aclose()
        raise HTTPException(status_code=503, detail=f"{VISION_INDISPONIVEL}: {exc}") from exc

    if response.status_code != 200:
        await response.aread()
        await response.aclose()
        await client_http.aclose()
        raise HTTPException(status_code=response.status_code, detail=_detalhe(response))

    async def repassar():
        try:
            async for pedaco in response.aiter_raw():
                yield pedaco
        finally:
            await response.aclose()
            await client_http.aclose()

    return StreamingResponse(
        repassar(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{id_sessao}/pendentes/{pendente_id}", response_model=AssisChatResultadoOut,
             summary="Aceita ou descarta perguntas sugeridas a partir de um anexo", responses=ERROS)
async def resolver_pendente(id_sessao: str, pendente_id: str, corpo: AssisChatPendenteIn,
                            token: str = Depends(validar_token_bearer)):
    return await _proxy("POST", f"{BASE}/{id_sessao}/pendentes/{pendente_id}", token, json=corpo.model_dump())


@router.patch("/sessions/{id_sessao}/draft", response_model=AssisChatResultadoOut,
              summary="Edita o rascunho diretamente (painel de pré-visualização)", responses=ERROS)
async def editar_draft(id_sessao: str, corpo: AssisChatDraftPatchIn, token: str = Depends(validar_token_bearer)):
    return await _proxy("PATCH", f"{BASE}/{id_sessao}/draft", token, json=corpo.model_dump())


@router.post("/sessions/{id_sessao}/finalizar", response_model=AssisChatFinalizarOut,
             summary="Valida o rascunho e cria o formulário",
             responses={**ERROS, 422: {"description": "Rascunho incompleto (lista de problemas)"}})
async def finalizar(id_sessao: str, token: str = Depends(validar_token_bearer)):
    return await _proxy("POST", f"{BASE}/{id_sessao}/finalizar", token)
