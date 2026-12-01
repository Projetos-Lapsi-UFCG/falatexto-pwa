from typing import Optional

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, HTTPException, Query, status

from ..database import db
from ..models import MessageOut
from ..models.submission import SubmissionCreate, SubmissionListOut, SubmissionOut
from ..soft_delete import (
    ATIVO,
    agora_utc,
    campos_exclusao,
    campos_restauracao,
    esta_excluido,
    verificar_prazo_restauracao,
)

router = APIRouter(prefix="/submissions", tags=["submissions"])

SUBMISSION_NAO_ENCONTRADA = "Submissão não encontrada"


@router.post(
    "",
    response_model=SubmissionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Salva um formulário preenchido",
    description=(
        "Recebe as respostas de um formulário preenchido (dados do paciente, "
        "respostas por pergunta/opção e dados de encerramento) e as persiste "
        "como uma submissão. O formato das respostas é livre para acomodar "
        "qualquer estrutura de formulário/seções/perguntas."
    ),
)
def criar_submission(submission: SubmissionCreate):
    if db.forms.find_one({"_id": submission.formId, "deletedAt": {"$ne": None}}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="O formulário desta submissão está excluído")

    nova_submission = submission.model_dump()
    nova_submission["submittedAt"] = agora_utc()

    resultado = db.submissions.insert_one(nova_submission)

    nova_submission["_id"] = str(resultado.inserted_id)
    return nova_submission


@router.get(
    "",
    response_model=SubmissionListOut,
    summary="Lista submissões",
    description="Retorna as submissões mais recentes primeiro, com filtros opcionais.",
)
def listar_submissions(
    formId: Optional[str] = Query(None, description="Filtra pelo id do formulário"),
    entity: Optional[str] = Query(None, description="Filtra pela entidade/instituição"),
    status_filtro: Optional[str] = Query(
        None, alias="status", description="Filtra por status (draft ou completed)"
    ),
    limit: int = Query(100, ge=1, le=500),
    include_deleted: bool = Query(False, description="Inclui submissões excluídas"),
):
    filtro = {} if include_deleted else dict(ATIVO)
    if formId is not None:
        filtro["formId"] = formId
    if entity is not None:
        filtro["entity"] = entity
    if status_filtro is not None:
        filtro["status"] = status_filtro

    submissions = list(
        db.submissions.find(filtro).sort("submittedAt", -1).limit(limit)
    )
    for submission in submissions:
        submission["_id"] = str(submission["_id"])

    return {"submissions": submissions}


@router.get(
    "/{submission_id}",
    response_model=SubmissionOut,
    summary="Busca uma submissão pelo id",
    responses={404: {"description": SUBMISSION_NAO_ENCONTRADA}},
)
def buscar_submission_por_id(submission_id: str):
    try:
        object_id = ObjectId(submission_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail=SUBMISSION_NAO_ENCONTRADA)

    submission = db.submissions.find_one({"_id": object_id, **ATIVO})

    if submission is None:
        raise HTTPException(status_code=404, detail=SUBMISSION_NAO_ENCONTRADA)

    submission["_id"] = str(submission["_id"])
    return submission


def _object_id(submission_id: str) -> ObjectId:
    try:
        return ObjectId(submission_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail=SUBMISSION_NAO_ENCONTRADA)


@router.delete(
    "/{submission_id}",
    response_model=MessageOut,
    summary="Remove uma submissão (exclusão lógica)",
    description=(
        "Marca a submissão como excluída. Ela pode ser restaurada até `purgeAt`; "
        "depois disso o MongoDB a apaga definitivamente (índice TTL)."
    ),
    responses={404: {"description": SUBMISSION_NAO_ENCONTRADA}},
)
def deletar_submission(submission_id: str):
    object_id = _object_id(submission_id)
    submission = db.submissions.find_one({"_id": object_id})

    if submission is None:
        raise HTTPException(status_code=404, detail=SUBMISSION_NAO_ENCONTRADA)

    if not esta_excluido(submission):
        db.submissions.update_one(
            {"_id": object_id, **ATIVO}, {"$set": campos_exclusao(agora_utc())}
        )

    return {"mensagem": "Submissão removida com sucesso", "id": submission_id}


@router.post(
    "/{submission_id}/restore",
    response_model=MessageOut,
    summary="Restaura uma submissão excluída",
    responses={
        404: {"description": SUBMISSION_NAO_ENCONTRADA},
        409: {"description": "Prazo de restauração expirado"},
    },
)
def restaurar_submission(submission_id: str):
    object_id = _object_id(submission_id)
    submission = db.submissions.find_one({"_id": object_id})

    if submission is None:
        raise HTTPException(status_code=404, detail=SUBMISSION_NAO_ENCONTRADA)

    if not esta_excluido(submission):
        return {"mensagem": "Submissão já está ativa", "id": submission_id}

    verificar_prazo_restauracao(submission)

    db.submissions.update_one(
        {"_id": object_id, "deletedAt": submission["deletedAt"]},
        {"$set": campos_restauracao(agora_utc())},
    )

    return {"mensagem": "Submissão restaurada com sucesso", "id": submission_id}
