from fastapi import APIRouter, HTTPException, Query, status

from ..database import client, db
from ..models import MessageOut
from ..models.form import FormCreate, FormListOut, FormOut, FormUpdate
from ..models.section import SectionCreate, SectionListOut, SectionOut
from ..soft_delete import (
    ATIVO,
    agora_utc,
    campos_exclusao,
    campos_restauracao,
    coletar_dependencias_formulario,
    esta_excluido,
    extrair_id as _extrair_id,
    verificar_prazo_restauracao,
)

router = APIRouter(prefix="/forms", tags=["forms"])

FORM_NAO_ENCONTRADO = "Formulário não encontrado"


@router.get(
    "",
    response_model=FormListOut,
    summary="Lista todos os formulários",
    description=(
        "Retorna uma versão resumida (id, nome e metadata) de cada formulário cadastrado. "
        "Formulários excluídos só aparecem com `include_deleted=true`."
    ),
)
def listar_forms(
    include_deleted: bool = Query(False, description="Inclui formulários excluídos"),
):
    forms = list(
        db.forms.find(
            {} if include_deleted else ATIVO,
            {"_id": 1, "name": 1, "metadata": 1, "sections": 1,
             "deletedAt": 1, "purgeAt": 1, "updatedAt": 1},
        )
    )

    # Extração segura de IDs de seções
    all_section_ids = {
        _extrair_id(sid)
        for form in forms
        for sid in form.get("sections", [])
        if _extrair_id(sid) is not None
    }

    sections = list(
        db.sections.find(
            {"_id": {"$in": list(all_section_ids)}},
            {"_id": 1, "questions": 1, "subSections": 1, "deletedAt": 1, "deletedByCascade": 1},
        )
    )
    sections_by_id = {section["_id"]: section for section in sections}

    # Extração segura de IDs de subseções
    all_subsection_ids = {
        _extrair_id(sub)
        for section in sections
        for sub in section.get("subSections", [])
        if _extrair_id(sub) is not None
    }

    subsections = list(
        db.sections.find(
            {"_id": {"$in": list(all_subsection_ids)}},
            {"_id": 1, "questions": 1, "deletedAt": 1, "deletedByCascade": 1},
        )
    )
    subsections_by_id = {subsection["_id"]: subsection for subsection in subsections}

    # Extração segura de IDs de questões
    all_question_ids = set()
    for section in sections + subsections:
        for q in section.get("questions", []):
            qid = _extrair_id(q)
            if qid is not None:
                all_question_ids.add(qid)

    questions = list(
        db.questions.find(
            {"_id": {"$in": list(all_question_ids)}},
            {"_id": 1, "compositeFields": 1, "deletedAt": 1, "deletedByCascade": 1},
        )
    )
    questions_by_id = {question["_id"]: question for question in questions}

    def visivel(item: dict, form: dict) -> bool:
        """Itens ativos contam; num formulário excluído, contam também os que caíram com ele."""
        if not esta_excluido(item):
            return True
        return esta_excluido(form) and item.get("deletedByCascade") == form["_id"]

    # Extração segura de campos compostos filhos
    composite_child_ids = {
        _extrair_id(child)
        for question in questions
        for child in question.get("compositeFields", [])
        if _extrair_id(child) is not None
    }

    for form in forms:
        question_ids = set()
        for raw_sid in form.get("sections", []):
            section_id = _extrair_id(raw_sid)
            section = sections_by_id.get(section_id)
            if not section or not visivel(section, form):
                continue

            for q in section.get("questions", []):
                qid = _extrair_id(q)
                if qid is not None:
                    question_ids.add(qid)

            for raw_subid in section.get("subSections", []):
                sub_id = _extrair_id(raw_subid)
                subsection = subsections_by_id.get(sub_id)
                if subsection and visivel(subsection, form):
                    for q in subsection.get("questions", []):
                        qid = _extrair_id(q)
                        if qid is not None:
                            question_ids.add(qid)

        question_ids = {
            qid for qid in question_ids
            if qid in questions_by_id and visivel(questions_by_id[qid], form)
        }
        form["questionCount"] = len(question_ids - composite_child_ids)
        form["_id"] = str(form["_id"])

    return {"forms": forms}


@router.get(
    "/{form_id}",
    response_model=FormOut,
    summary="Busca um formulário pelo id",
    responses={404: {"description": FORM_NAO_ENCONTRADO}},
)
def buscar_form_por_id(form_id: str):
    form = db.forms.find_one({"_id": form_id, **ATIVO})

    if form is None:
        raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

    form["_id"] = str(form["_id"])
    return form


@router.post(
    "",
    response_model=FormOut,
    status_code=status.HTTP_201_CREATED,
    summary="Cria um novo formulário",
    responses={400: {"description": "Já existe um formulário com esse id"}},
)
def criar_form(form: FormCreate):
    form_existente = db.forms.find_one({"_id": form.id})

    if form_existente is not None:
        raise HTTPException(
            status_code=400, detail="Já existe um formulário com esse id"
        )

    novo_form = {
        "_id": form.id,
        "name": form.name,
        "sections": form.sections,
        "metadata": form.metadata.model_dump(),
    }

    db.forms.insert_one(novo_form)

    return novo_form


@router.put(
    "/{form_id}",
    response_model=FormOut,
    summary="Atualiza um formulário existente",
    responses={404: {"description": FORM_NAO_ENCONTRADO}},
)
def atualizar_form(form_id: str, form: FormUpdate):
    form_existente = db.forms.find_one({"_id": form_id})

    if form_existente is None:
        raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

    if esta_excluido(form_existente):
        raise HTTPException(status_code=409, detail="Restaure o formulário antes de editá-lo")

    dados_atualizados = {
        "name": form.name,
        "sections": form.sections,
        "metadata": form.metadata.model_dump(),
        "updatedAt": agora_utc(),
    }

    db.forms.update_one({"_id": form_id}, {"$set": dados_atualizados})

    form_atualizado = db.forms.find_one({"_id": form_id})
    form_atualizado["_id"] = str(form_atualizado["_id"])

    return form_atualizado


@router.delete(
    "/{form_id}",
    response_model=MessageOut,
    summary="Remove um formulário (exclusão lógica)",
    description=(
        "Marca o formulário e, em cascata, suas seções, subseções e perguntas como "
        "excluídos, numa única transação. Itens que já estavam excluídos não são "
        "alterados. As submissões do formulário não são afetadas. Pode ser restaurado "
        "até `purgeAt`."
    ),
    responses={
        404: {"description": FORM_NAO_ENCONTRADO},
        409: {"description": "Seção ou pergunta compartilhada com outro formulário"},
    },
)
def deletar_form(form_id: str):
    with client.start_session() as session, session.start_transaction():
        form = db.forms.find_one({"_id": form_id}, session=session)

        if form is None:
            raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

        if esta_excluido(form):
            return {"mensagem": "Formulário removido com sucesso", "id": form_id}

        dependencias = coletar_dependencias_formulario(form, session=session)
        exclusao = {**campos_exclusao(agora_utc()), "deletedByCascade": form_id}

        for colecao, ids in ((db.questions, dependencias["questions"]),
                             (db.sections, dependencias["sections"])):
            colecao.update_many(
                {"_id": {"$in": ids}, **ATIVO}, {"$set": exclusao}, session=session
            )

        db.forms.update_one(
            {"_id": form_id}, {"$set": campos_exclusao(exclusao["deletedAt"])}, session=session
        )

    return {"mensagem": "Formulário removido com sucesso", "id": form_id}


@router.post(
    "/{form_id}/restore",
    response_model=MessageOut,
    summary="Restaura um formulário excluído",
    description=(
        "Restaura o formulário e os itens excluídos pela cascata dele, numa única "
        "transação. Itens excluídos individualmente antes continuam excluídos."
    ),
    responses={
        404: {"description": FORM_NAO_ENCONTRADO},
        409: {"description": "Prazo de restauração expirado"},
    },
)
def restaurar_form(form_id: str):
    with client.start_session() as session, session.start_transaction():
        form = db.forms.find_one({"_id": form_id}, session=session)

        if form is None:
            raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

        if not esta_excluido(form):
            return {"mensagem": "Formulário já está ativo", "id": form_id}

        verificar_prazo_restauracao(form)

        restauracao = {"$set": campos_restauracao(agora_utc()), "$unset": {"deletedByCascade": ""}}
        for colecao in (db.questions, db.sections):
            colecao.update_many({"deletedByCascade": form_id}, restauracao, session=session)

        db.forms.update_one(
            {"_id": form_id}, {"$set": restauracao["$set"]}, session=session
        )

    return {"mensagem": "Formulário restaurado com sucesso", "id": form_id}


@router.get(
    "/{form_id}/sections",
    response_model=SectionListOut,
    summary="Lista as seções de um formulário",
    description="Retorna as seções do formulário na mesma ordem em que estão referenciadas nele.",
    responses={404: {"description": FORM_NAO_ENCONTRADO}},
)
def listar_sections_do_form(form_id: str):
    form = db.forms.find_one({"_id": form_id, **ATIVO})

    if form is None:
        raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

    raw_section_ids = form.get("sections", [])
    section_ids = [
        _extrair_id(s) for s in raw_section_ids if _extrair_id(s) is not None
    ]

    sections_encontradas = list(db.sections.find({"_id": {"$in": section_ids}, **ATIVO}))

    sections_por_id = {section["_id"]: section for section in sections_encontradas}

    sections_ordenadas = []
    for section_id in section_ids:
        if section_id in sections_por_id:
            section = sections_por_id[section_id]
            section["_id"] = str(section["_id"])
            sections_ordenadas.append(section)

    return {"form_id": form_id, "sections": sections_ordenadas}


@router.post(
    "/{form_id}/sections",
    response_model=SectionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Cria uma seção diretamente em um formulário",
    description="Cria a seção e adiciona sua referência à lista de seções do formulário informado.",
    responses={
        404: {"description": FORM_NAO_ENCONTRADO},
        400: {"description": "Já existe uma seção com esse id"},
    },
)
def criar_section_no_form(form_id: str, section: SectionCreate):
    form = db.forms.find_one({"_id": form_id})

    if form is None:
        raise HTTPException(status_code=404, detail=FORM_NAO_ENCONTRADO)

    if esta_excluido(form):
        raise HTTPException(status_code=409, detail="Restaure o formulário antes de editá-lo")

    section_existente = db.sections.find_one({"_id": section.id})

    if section_existente is not None:
        raise HTTPException(status_code=400, detail="Já existe uma seção com esse id")

    nova_section = {
        "_id": section.id,
        "title": section.title,
        "parentItem": form_id,
        "subSections": section.subSections,
        "questions": section.questions,
        "tags": section.tags,
    }

    db.sections.insert_one(nova_section)

    db.forms.update_one({"_id": form_id}, {"$addToSet": {"sections": section.id}})

    nova_section["_id"] = str(nova_section["_id"])
    return nova_section