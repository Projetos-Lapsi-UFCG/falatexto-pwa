from fastapi import APIRouter, HTTPException

from ..database import db
from ..models import MessageOut
from ..soft_delete import (
    ATIVO,
    agora_utc,
    campos_exclusao,
    campos_restauracao,
    encontrar_pai_da_secao,
    esta_excluido,
    ids_de,
    verificar_prazo_restauracao,
)

router = APIRouter(tags=["sections"])

SECTION_NAO_ENCONTRADA = "Seção não encontrada"


@router.delete(
    "/sections/{section_id}",
    response_model=MessageOut,
    summary="Remove uma seção (exclusão lógica)",
    description=(
        "Marca a seção como excluída. O vínculo com o formulário ou a seção pai é "
        "mantido para permitir a restauração; a seção some das listagens. "
        "Falha se a seção ainda possuir perguntas ou subseções ativas."
    ),
    responses={
        404: {"description": SECTION_NAO_ENCONTRADA},
        400: {
            "description": (
                "A seção possui perguntas ou subseções ativas e não pode ser removida"
            )
        },
    },
)
def deletar_section(section_id: str):
    section = db.sections.find_one({"_id": section_id})

    if section is None:
        raise HTTPException(status_code=404, detail=SECTION_NAO_ENCONTRADA)

    if esta_excluido(section):
        return {"mensagem": "Seção removida com sucesso", "id": section_id}

    if db.questions.count_documents({"_id": {"$in": ids_de(section.get("questions"))}, **ATIVO}):
        raise HTTPException(
            status_code=400,
            detail="Não é possível remover a seção porque ela possui perguntas associadas",
        )

    if db.sections.count_documents({"_id": {"$in": ids_de(section.get("subSections"))}, **ATIVO}):
        raise HTTPException(
            status_code=400,
            detail="Não é possível remover a seção porque ela possui subseções associadas",
        )

    db.sections.update_one(
        {"_id": section_id, **ATIVO}, {"$set": campos_exclusao(agora_utc())}
    )

    return {"mensagem": "Seção removida com sucesso", "id": section_id}


@router.post(
    "/sections/{section_id}/restore",
    response_model=MessageOut,
    summary="Restaura uma seção excluída",
    description=(
        "Restaura uma seção excluída individualmente. Seções excluídas junto com o "
        "formulário só voltam pela restauração do formulário."
    ),
    responses={
        404: {"description": SECTION_NAO_ENCONTRADA},
        409: {"description": "Prazo expirado, exclusão em cascata ou pai excluído"},
    },
)
def restaurar_section(section_id: str):
    section = db.sections.find_one({"_id": section_id})

    if section is None:
        raise HTTPException(status_code=404, detail=SECTION_NAO_ENCONTRADA)

    if not esta_excluido(section):
        return {"mensagem": "Seção já está ativa", "id": section_id}

    if section.get("deletedByCascade"):
        raise HTTPException(
            status_code=409, detail="Restaure a seção pela restauração do formulário"
        )

    verificar_prazo_restauracao(section)

    pai = encontrar_pai_da_secao(section_id)
    if pai is None:
        raise HTTPException(status_code=409, detail="Vínculo original da seção não encontrado")
    if esta_excluido(pai):
        raise HTTPException(status_code=409, detail="O item pai da seção está excluído")

    db.sections.update_one(
        {"_id": section_id, "deletedAt": section["deletedAt"]},
        {"$set": campos_restauracao(agora_utc())},
    )

    return {"mensagem": "Seção restaurada com sucesso", "id": section_id}
