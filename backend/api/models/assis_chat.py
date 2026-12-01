from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class AssisChatSessaoOut(BaseModel):
    """Estado de uma conversa com o Assis (mensagens, rascunho e pendências)."""

    model_config = ConfigDict(extra="allow")

    id_sessao: str
    stage: Literal["naming", "collecting", "reviewing", "finalized"]
    draft: Dict[str, Any]
    mensagens: List[Dict[str, Any]]
    pendentes: List[Dict[str, Any]]
    pode_finalizar: bool
    problemas: List[str]
    form_id: Optional[str] = None


class AssisChatResultadoOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    sessao: AssisChatSessaoOut
    resultados: List[Dict[str, Any]] = Field(default_factory=list)


class AssisChatFinalizarOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    form_id: str
    sessao: AssisChatSessaoOut


class AssisChatPendenteIn(BaseModel):
    acao: Literal["aceitar", "descartar"]
    indices: Optional[List[int]] = None


class AssisChatDraftPatchIn(BaseModel):
    ops: List[Dict[str, Any]]
