from fastapi import APIRouter, Body, HTTPException, status

from ..database import db
from ..models import MessageOut
from ..models.question import QuestionCreate, QuestionListOut, QuestionOut, QuestionUpdate
from ..soft_delete import (
    ATIVO,
    agora_utc,
    campos_exclusao,
    campos_restauracao,
    esta_excluido,
    verificar_prazo_restauracao,
    verificar_secao_e_ancestrais_ativos,
)

router = APIRouter(tags=["questions"])

SECTION_NAO_ENCONTRADA = "Seção não encontrada"
QUESTION_NAO_ENCONTRADA = "Pergunta não encontrada"

QUESTION_EXAMPLES = {
    "aberta": {
        "summary": "Pergunta aberta",
        "description": "Resposta de texto livre, sem options nem compositeFields.",
        "value": {
            "id": "q_queixa_principal",
            "title": "Queixa principal",
            "type": "ABERTA",
            "options": [],
            "compositeFields": [],
        },
    },
    "aberta_data": {
        "summary": "Pergunta aberta com dica de formato (data)",
        "description": (
            "Pergunta ABERTA cujo inputFormat orienta o frontend a renderizar "
            "um seletor de data em vez de um campo de texto livre."
        ),
        "value": {
            "id": "q_data_nascimento",
            "title": "Data de nascimento",
            "type": "ABERTA",
            "options": [],
            "compositeFields": [],
            "inputFormat": "data",
        },
    },
    "estimulada_ou_multipla": {
        "summary": "Pergunta estimulada ou múltipla",
        "description": "Escolha entre opções pré-definidas; exige options.",
        "value": {
            "id": "q_sexo",
            "title": "Sexo",
            "type": "ESTIMULADA",
            "options": [
                {"label": "Feminino", "value": "F"},
                {"label": "Masculino", "value": "M"},
            ],
            "compositeFields": [],
        },
    },
    "estimulada_com_complemento": {
        "summary": "Pergunta estimulada com opção complementar",
        "description": (
            "Opção com hasComplement=True revela um campo extra na UI quando "
            "selecionada (ex.: 'Outro, qual?')."
        ),
        "value": {
            "id": "q_alergia",
            "title": "Possui alguma alergia?",
            "type": "ESTIMULADA",
            "options": [
                {"label": "Não", "value": "nao"},
                {
                    "label": "Sim",
                    "value": "sim",
                    "hasComplement": True,
                    "complementLabel": "Qual?",
                    "complementType": "text",
                },
            ],
            "compositeFields": [],
        },
    },
    "composta": {
        "summary": "Pergunta composta",
        "description": "Agrupa outras perguntas por id; exige compositeFields.",
        "value": {
            "id": "q_endereco",
            "title": "Endereço",
            "type": "COMPOSTA",
            "options": [],
            "compositeFields": ["q_rua", "q_numero", "q_cidade"],
        },
    },
}


@router.get(
    "/sections/{section_id}/questions",
    response_model=QuestionListOut,
    summary="Lista as perguntas de uma seção",
    description="Retorna as perguntas na mesma ordem em que estão referenciadas na seção.",
    responses={404: {"description": SECTION_NAO_ENCONTRADA}},
)
def listar_questions_da_section(section_id: str):
    section = db.sections.find_one({"_id": section_id, **ATIVO})

    if section is None:
        raise HTTPException(status_code=404, detail=SECTION_NAO_ENCONTRADA)

    question_ids = section.get("questions", [])

    questions_encontradas = list(db.questions.find({"_id": {"$in": question_ids}, **ATIVO}))

    questions_por_id = {question["_id"]: question for question in questions_encontradas}

    questions_ordenadas = []
    for question_id in question_ids:
        if question_id in questions_por_id:
            question = questions_por_id[question_id]
            question["_id"] = str(question["_id"])
            questions_ordenadas.append(question)

    return {"section_id": section_id, "questions": questions_ordenadas}


@router.post(
    "/sections/{section_id}/questions",
    response_model=QuestionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Cria uma pergunta em uma seção",
    description=(
        "Cria a pergunta e adiciona sua referência à lista de perguntas da seção. "
        "As regras de `options`/`compositeFields` variam por `type` "
        "(veja os exemplos disponíveis)."
    ),
    responses={
        404: {"description": SECTION_NAO_ENCONTRADA},
        400: {"description": "Já existe uma pergunta com esse id"},
    },
)
def criar_question_na_section(
    section_id: str,
    question: QuestionCreate = Body(..., openapi_examples=QUESTION_EXAMPLES),
):
    # 404 se a seção não existe; 409 se ela ou algum ancestral está excluído.
    verificar_secao_e_ancestrais_ativos(section_id)

    question_existente = db.questions.find_one({"_id": question.id})

    if question_existente is not None:
        if esta_excluido(question_existente):
            raise HTTPException(
                status_code=409,
                detail="Já existe uma pergunta excluída com esse id; restaure-a ou use outro id",
            )
        raise HTTPException(
            status_code=400, detail="Já existe uma pergunta com esse id"
        )

    nova_question = {
        "_id": question.id,
        "parentItem": section_id,
        "title": question.title,
        "type": question.type.value,
        "options": [option.model_dump() for option in question.options],
        "compositeFields": question.compositeFields,
        "inputFormat": question.inputFormat,
    }

    db.questions.insert_one(nova_question)

    db.sections.update_one(
        {"_id": section_id}, {"$addToSet": {"questions": question.id}}
    )

    nova_question["_id"] = str(nova_question["_id"])
    return nova_question


@router.get(
    "/questions/{question_id}",
    response_model=QuestionOut,
    summary="Busca uma pergunta pelo id",
    responses={404: {"description": QUESTION_NAO_ENCONTRADA}},
)
def buscar_question_por_id(question_id: str):
    question = db.questions.find_one({"_id": question_id, **ATIVO})

    if question is None:
        raise HTTPException(status_code=404, detail=QUESTION_NAO_ENCONTRADA)

    question["_id"] = str(question["_id"])
    return question


@router.put(
    "/questions/{question_id}",
    response_model=QuestionOut,
    summary="Atualiza uma pergunta existente",
    responses={404: {"description": QUESTION_NAO_ENCONTRADA}},
)
def atualizar_question(
    question_id: str,
    question: QuestionUpdate = Body(..., openapi_examples=QUESTION_EXAMPLES),
):
    question_existente = db.questions.find_one({"_id": question_id})

    if question_existente is None:
        raise HTTPException(status_code=404, detail=QUESTION_NAO_ENCONTRADA)

    if esta_excluido(question_existente):
        raise HTTPException(status_code=409, detail="Restaure a pergunta antes de editá-la")

    dados_atualizados = {
        "title": question.title,
        "type": question.type.value,
        "options": [option.model_dump() for option in question.options],
        "compositeFields": question.compositeFields,
        "inputFormat": question.inputFormat,
        "updatedAt": agora_utc(),
    }

    db.questions.update_one({"_id": question_id}, {"$set": dados_atualizados})

    question_atualizada = db.questions.find_one({"_id": question_id})
    question_atualizada["_id"] = str(question_atualizada["_id"])

    return question_atualizada


@router.delete(
    "/questions/{question_id}",
    response_model=MessageOut,
    summary="Remove uma pergunta (exclusão lógica)",
    description=(
        "Marca a pergunta como excluída. O vínculo com a seção é mantido para permitir "
        "a restauração; a pergunta some das listagens. Falha se a pergunta for subcampo "
        "de uma pergunta COMPOSTA ativa."
    ),
    responses={
        404: {"description": QUESTION_NAO_ENCONTRADA},
        409: {"description": "Pergunta usada por uma pergunta COMPOSTA ativa"},
    },
)
def deletar_question(question_id: str):
    question = db.questions.find_one({"_id": question_id})

    if question is None:
        raise HTTPException(status_code=404, detail=QUESTION_NAO_ENCONTRADA)

    if esta_excluido(question):
        return {"mensagem": "Pergunta removida com sucesso", "id": question_id}

    composta = db.questions.find_one(
        {"_id": {"$ne": question_id}, "compositeFields": question_id, **ATIVO}, {"_id": 1}
    )
    if composta is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A pergunta é subcampo da pergunta composta ativa {composta['_id']}",
        )

    db.questions.update_one(
        {"_id": question_id, **ATIVO}, {"$set": campos_exclusao(agora_utc())}
    )

    return {"mensagem": "Pergunta removida com sucesso", "id": question_id}


@router.post(
    "/questions/{question_id}/restore",
    response_model=MessageOut,
    summary="Restaura uma pergunta excluída",
    description=(
        "Restaura uma pergunta excluída individualmente. Perguntas excluídas junto com "
        "o formulário só voltam pela restauração do formulário."
    ),
    responses={
        404: {"description": QUESTION_NAO_ENCONTRADA},
        409: {"description": "Prazo expirado, exclusão em cascata ou pai excluído"},
    },
)
def restaurar_question(question_id: str):
    question = db.questions.find_one({"_id": question_id})

    if question is None:
        raise HTTPException(status_code=404, detail=QUESTION_NAO_ENCONTRADA)

    if not esta_excluido(question):
        return {"mensagem": "Pergunta já está ativa", "id": question_id}

    if question.get("deletedByCascade"):
        raise HTTPException(
            status_code=409, detail="Restaure a pergunta pela restauração do formulário"
        )

    verificar_prazo_restauracao(question)

    section = db.sections.find_one({"questions": question_id}, {"_id": 1})
    if section is not None:
        verificar_secao_e_ancestrais_ativos(section["_id"])

    composta = db.questions.find_one({"compositeFields": question_id})
    if composta is not None and esta_excluido(composta):
        raise HTTPException(
            status_code=409, detail="A pergunta composta desta pergunta está excluída"
        )

    if section is None and composta is None:
        raise HTTPException(status_code=409, detail="Vínculo original da pergunta não encontrado")

    db.questions.update_one(
        {"_id": question_id, "deletedAt": question["deletedAt"]},
        {"$set": campos_restauracao(agora_utc())},
    )

    return {"mensagem": "Pergunta restaurada com sucesso", "id": question_id}
