"""Regras de exclusão lógica (soft delete) compartilhadas pelos routers.

Um documento excluído recebe `deletedAt`, `purgeAt` (fim do prazo de
restauração) e `updatedAt`. Documentos excluídos pela cascata de um formulário
recebem também `deletedByCascade` com o id desse formulário, para que só a
restauração do formulário os traga de volta.

Os vínculos entre formulário, seções e perguntas são seguidos pelas listas de
referência (`sections`, `subSections`, `questions`, `compositeFields`), e não
por `parentItem` ou pelo prefixo dos ids: formulários criados pelo Vision
Engine e pelo Assis usam UUID como id e nem sempre preenchem `parentItem`.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException

from .config import SOFT_DELETE_RETENTION_DAYS
from .database import db

# No MongoDB, {"campo": None} casa tanto com null quanto com campo ausente,
# então também cobre documentos gravados antes do soft delete existir.
ATIVO = {"deletedAt": None}


def extrair_id(item: Any) -> Any:
    """Extrai o id de uma referência, seja ela o próprio id ou um dicionário."""
    if isinstance(item, dict):
        return item.get("_id") or item.get("id")
    return item


def ids_de(referencias: list) -> list:
    return [i for i in (extrair_id(r) for r in referencias or []) if i is not None]


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def esta_excluido(documento: dict) -> bool:
    return documento.get("deletedAt") is not None


def campos_exclusao(agora: datetime) -> dict:
    return {
        "deletedAt": agora,
        "purgeAt": agora + timedelta(days=SOFT_DELETE_RETENTION_DAYS),
        "updatedAt": agora,
    }


def campos_restauracao(agora: datetime) -> dict:
    return {"deletedAt": None, "purgeAt": None, "updatedAt": agora}


def verificar_prazo_restauracao(documento: dict) -> None:
    purge_at = documento.get("purgeAt")

    if not isinstance(purge_at, datetime):
        raise HTTPException(status_code=409, detail="Prazo de restauração não encontrado")

    # O PyMongo devolve datetimes sem fuso; o MongoDB grava sempre em UTC.
    if purge_at.tzinfo is None:
        purge_at = purge_at.replace(tzinfo=timezone.utc)

    if purge_at < agora_utc():
        raise HTTPException(status_code=409, detail="Prazo de restauração expirado")


def _referencia_em(campo: str, ids: list) -> dict:
    """Filtro que casa ids guardados como string ou como {"_id": ...}."""
    return {"$or": [{campo: {"$in": ids}}, {f"{campo}._id": {"$in": ids}}]}


def encontrar_pai_da_secao(section_id: str, session=None) -> Optional[dict]:
    """Devolve o formulário ou a seção que referencia a seção, se houver."""
    filtro = _referencia_em("sections", [section_id])
    pai = db.forms.find_one(filtro, session=session)
    if pai is not None:
        return pai
    return db.sections.find_one(_referencia_em("subSections", [section_id]), session=session)


def verificar_secao_e_ancestrais_ativos(section_id: str, session=None) -> dict:
    """Garante que a seção e todos os seus ancestrais existem e estão ativos."""
    section = db.sections.find_one({"_id": section_id}, session=session)

    if section is None:
        raise HTTPException(status_code=404, detail="Seção não encontrada")

    visitados = set()
    atual = section
    while atual is not None:
        if atual["_id"] in visitados:
            raise HTTPException(status_code=409, detail="Referência circular entre seções")
        visitados.add(atual["_id"])

        if esta_excluido(atual):
            raise HTTPException(
                status_code=409,
                detail=f"Item excluído na hierarquia: {atual['_id']}",
            )

        # Um formulário não tem pai; uma seção sobe para quem a referencia.
        atual = encontrar_pai_da_secao(atual["_id"], session) if "sections" not in atual else None

    return section


def coletar_dependencias_formulario(form: dict, session=None) -> dict:
    """Lista as seções, subseções e perguntas que a cascata do formulário alcança.

    Referências quebradas são ignoradas (não há o que excluir). Recusa a
    cascata quando algum item também é referenciado de fora do formulário,
    para não excluir conteúdo de outro formulário.
    """
    form_id = form["_id"]

    secoes: set = set()
    perguntas_diretas: list = []
    pendentes = ids_de(form.get("sections"))
    while pendentes:
        novas = [s for s in dict.fromkeys(pendentes) if s not in secoes]
        pendentes = []
        for section in db.sections.find({"_id": {"$in": novas}}, session=session):
            secoes.add(section["_id"])
            pendentes.extend(ids_de(section.get("subSections")))
            perguntas_diretas.extend(ids_de(section.get("questions")))

    # Inclui os subcampos das perguntas COMPOSTA, que podem não estar listados na seção.
    perguntas: set = set()
    pendentes = perguntas_diretas
    while pendentes:
        novas = [q for q in dict.fromkeys(pendentes) if q not in perguntas]
        pendentes = []
        for question in db.questions.find({"_id": {"$in": novas}}, session=session):
            perguntas.add(question["_id"])
            pendentes.extend(ids_de(question.get("compositeFields")))

    lista_secoes = sorted(secoes)
    lista_perguntas = sorted(perguntas)

    compartilhamentos = [
        (db.forms, {"_id": {"$ne": form_id}, **_referencia_em("sections", lista_secoes)}, "Seção"),
        (db.sections, {"_id": {"$nin": lista_secoes}, **_referencia_em("subSections", lista_secoes)}, "Seção"),
        (db.sections, {"_id": {"$nin": lista_secoes}, **_referencia_em("questions", lista_perguntas)}, "Pergunta"),
        (db.questions, {"_id": {"$nin": lista_perguntas}, **_referencia_em("compositeFields", lista_perguntas)}, "Pergunta"),
    ]
    for colecao, filtro, item in compartilhamentos:
        externo = colecao.find_one(filtro, {"_id": 1}, session=session)
        if externo is not None:
            raise HTTPException(
                status_code=409,
                detail=f"{item} do formulário também é usada por {externo['_id']}",
            )

    return {"sections": lista_secoes, "questions": lista_perguntas}
