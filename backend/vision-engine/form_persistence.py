"""Gravação de um formulário (forms / sections / questions) no formato exigido pela assis_api."""
from datetime import datetime
from typing import Any, Dict, List, Optional


def persistir_formulario(
    db,
    form_id: str,
    nome: str,
    secoes: List[Dict[str, Any]],
    origem: str,
    resumo_narrativo: str = "",
    criado_em: Optional[datetime] = None,
) -> str:
    """Grava o formulário e devolve seu id.

    Cada seção: {"_id", "title", "questions": [{"_id", "title", "type", ...}]}.
    As perguntas são gravadas na ordem dada; o _id de cada uma é usado como referência
    em `sections.questions` (e em `compositeFields` das perguntas COMPOSTA).
    """
    db.forms.insert_one({
        "_id": form_id,
        "name": nome,
        "title": nome,
        "department": "Atendimento Clínico",
        "metadata": {"version": "1.0", "active": True, "origem": origem},
        "sections": [s["_id"] for s in secoes],
        "resumo_narrativo": resumo_narrativo,
        "criado_em": criado_em or datetime.utcnow(),
    })

    secoes_doc = []
    questoes_doc = []
    for ordem, secao in enumerate(secoes, start=1):
        perguntas = secao.get("questions", [])
        secoes_doc.append({
            "_id": secao["_id"],
            "form_id": form_id,
            "title": secao.get("title") or "Geral",
            "order": ordem,
            "parentItem": "",
            "subSections": [],
            "questions": [q["_id"] for q in perguntas],
            "tags": [],
        })
        for q in perguntas:
            titulo = q.get("title") or q.get("label") or "Pergunta sem título"
            doc = {
                "_id": q["_id"],
                "section_id": secao["_id"],
                "form_id": form_id,
                "title": titulo,
                "label": titulo,
                "type": q.get("type", "ABERTA"),
                "required": bool(q.get("required", False)),
                "placeholder": q.get("placeholder", ""),
                "options": q.get("options", []),
                "parentItem": q.get("parentItem") or "",
                "compositeFields": q.get("compositeFields", []),
            }
            if q.get("inputFormat"):
                doc["inputFormat"] = q["inputFormat"]
            questoes_doc.append(doc)

    if secoes_doc:
        db.sections.insert_many(secoes_doc)
    if questoes_doc:
        db.questions.insert_many(questoes_doc)
    return form_id
