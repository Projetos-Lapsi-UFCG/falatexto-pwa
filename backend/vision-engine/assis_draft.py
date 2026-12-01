"""Memória estruturada (rascunho) do chat do Assis.

A LLM não reescreve o formulário a cada turno: ela propõe *operações* (adicionar
pergunta, renomear seção...) e este módulo as aplica de forma determinística,
gerando ids, removendo duplicatas e aplicando as mesmas regras de validação da
assis_api (backend/api/models/question.py). Módulo puro, sem I/O.
"""
import re
import unicodedata
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

TipoPergunta = Literal["ABERTA", "ESTIMULADA", "MULTIPLA", "COMPOSTA"]
FormatoEntrada = Literal["texto", "data", "numero"]

TITULO_MIN, TITULO_MAX = 3, 200
NOME_FORM_MIN, NOME_FORM_MAX = 3, 120
OPCAO_LABEL_MAX, OPCAO_VALUE_MAX = 80, 40
SECAO_PADRAO = "Geral"


class DraftOption(BaseModel):
    label: str
    value: str


class DraftQuestion(BaseModel):
    id: str
    title: str
    type: TipoPergunta = "ABERTA"
    options: List[DraftOption] = Field(default_factory=list)
    inputFormat: Optional[FormatoEntrada] = None
    required: bool = False
    compositeFields: List[str] = Field(default_factory=list)
    parentItem: str = ""


class DraftSection(BaseModel):
    id: str
    title: str
    # Ordem de exibição; inclui os subcampos logo após a pergunta COMPOSTA pai
    questions: List[str] = Field(default_factory=list)


class Draft(BaseModel):
    form_name: Optional[str] = None
    sections: List[DraftSection] = Field(default_factory=list)
    questions: Dict[str, DraftQuestion] = Field(default_factory=dict)
    ready: bool = False


class OpResult(BaseModel):
    op: str
    ok: bool
    id: Optional[str] = None
    detalhe: str = ""


# ==============================================================================
# NORMALIZAÇÃO
# ==============================================================================
def remover_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )


def normalizar_titulo(texto: str) -> str:
    """Chave de comparação: minúsculas, sem acentos, sem pontuação, espaços únicos."""
    texto = remover_acentos(str(texto)).lower()
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return " ".join(texto.split())


def slugify(texto: str, max_len: int = 30) -> str:
    slug = normalizar_titulo(texto).replace(" ", "_")[:max_len].strip("_")
    return slug or "item"


def limpar_titulo(texto: Any) -> str:
    texto = re.sub(r"^[¿\?\s]+", "", str(texto or "")).strip()
    return re.sub(r"\s*:\s*$", "", texto)


def normalizar_tipo(valor: Any) -> Optional[str]:
    v = str(valor or "").lower().strip()
    if v in ("checkbox", "multipla", "múltipla", "multiple", "multi"):
        return "MULTIPLA"
    if v in ("radio", "select", "estimulada", "single", "escolha", "unica", "única"):
        return "ESTIMULADA"
    if v in ("composta", "composite", "grupo"):
        return "COMPOSTA"
    if v in ("aberta", "texto", "text", "textarea", "numero", "number", "data", "date", "open"):
        return "ABERTA"
    return None


def normalizar_formato(valor: Any) -> Optional[str]:
    v = remover_acentos(str(valor or "")).lower().strip()
    if v in ("data", "date"):
        return "data"
    if v in ("numero", "number", "numerico", "int", "float"):
        return "numero"
    if v in ("texto", "text", "textarea", "string"):
        return "texto"
    return None


# ==============================================================================
# CONSULTAS
# ==============================================================================
def _id_unico(base: str, existentes) -> str:
    candidato, n = base, 2
    while candidato in existentes:
        candidato = f"{base}_{n}"
        n += 1
    return candidato


def _secao(draft: Draft, section_id: Optional[str]) -> Optional[DraftSection]:
    return next((s for s in draft.sections if s.id == section_id), None)


def _secao_por_titulo(draft: Draft, titulo: str) -> Optional[DraftSection]:
    chave = normalizar_titulo(titulo)
    return next((s for s in draft.sections if normalizar_titulo(s.title) == chave), None)


def _secao_da_pergunta(draft: Draft, question_id: str) -> Optional[DraftSection]:
    return next((s for s in draft.sections if question_id in s.questions), None)


def _pergunta_duplicada(draft: Draft, titulo: str, ignorar_id: Optional[str] = None) -> Optional[str]:
    """Id de uma pergunta de topo com o mesmo título normalizado, se houver."""
    chave = normalizar_titulo(titulo)
    for q in draft.questions.values():
        if q.parentItem or q.id == ignorar_id:
            continue
        if normalizar_titulo(q.title) == chave:
            return q.id
    return None


# ==============================================================================
# CONSTRUÇÃO E VALIDAÇÃO DE PERGUNTAS
# ==============================================================================
def _montar_opcoes(raw: Any) -> List[DraftOption]:
    opcoes: List[DraftOption] = []
    vistos, valores = set(), set()
    for item in raw or []:
        label = item.get("label") or item.get("text") or item.get("value") if isinstance(item, dict) else item
        label = limpar_titulo(label)[:OPCAO_LABEL_MAX].strip()
        chave = normalizar_titulo(label)
        if not label or chave in vistos:
            continue
        vistos.add(chave)
        value = _id_unico(slugify(label, OPCAO_VALUE_MAX - 3), valores)
        valores.add(value)
        opcoes.append(DraftOption(label=label, value=value))
    return opcoes


def validar_pergunta(q: DraftQuestion) -> Optional[str]:
    """Mesmas regras de QuestionBase.validar_regras_por_tipo (assis_api)."""
    if not (TITULO_MIN <= len(q.title) <= TITULO_MAX):
        return f"o título deve ter entre {TITULO_MIN} e {TITULO_MAX} caracteres"
    if q.type == "ABERTA":
        if q.options:
            return "perguntas abertas não têm opções"
        if q.compositeFields:
            return "perguntas abertas não têm subcampos"
    elif q.type in ("ESTIMULADA", "MULTIPLA"):
        if len(q.options) < 2:
            return "perguntas de escolha precisam de pelo menos 2 opções"
        if q.compositeFields:
            return "perguntas de escolha não têm subcampos"
        if q.inputFormat is not None:
            return "formato de entrada só vale para perguntas abertas"
    elif q.type == "COMPOSTA":
        if q.options:
            return "perguntas compostas não têm opções"
        if not q.compositeFields:
            return "perguntas compostas precisam de subcampos"
        if q.inputFormat is not None:
            return "formato de entrada só vale para perguntas abertas"
    return None


def _inferir_tipo(op: Dict[str, Any], atual: Optional[str] = None) -> str:
    tipo = normalizar_tipo(op.get("type"))
    if tipo:
        return tipo
    if op.get("sub_fields"):
        return "COMPOSTA"
    if op.get("options"):
        return "ESTIMULADA"
    return atual or "ABERTA"


def _criar_subcampos(draft: Draft, pai: DraftQuestion, raw: List[Any]) -> Tuple[List[str], Optional[str]]:
    """Cria os subcampos ABERTA de uma COMPOSTA. Devolve (ids, erro)."""
    ids: List[str] = []
    vistos = set()
    for item in raw or []:
        titulo = limpar_titulo(item.get("title") if isinstance(item, dict) else item)
        chave = normalizar_titulo(titulo)
        if not chave or chave in vistos:
            continue
        vistos.add(chave)
        formato = normalizar_formato(item.get("input_format") if isinstance(item, dict) else None)
        sub = DraftQuestion(
            id=_id_unico(f"{pai.id}_{slugify(titulo, 20)}", draft.questions),
            title=titulo,
            type="ABERTA",
            inputFormat=formato or "texto",
            parentItem=pai.id,
        )
        erro = validar_pergunta(sub)
        if erro:
            return [], f"subcampo '{titulo}': {erro}"
        draft.questions[sub.id] = sub
        ids.append(sub.id)
    return ids, None


def _remover_subcampos(draft: Draft, pai: DraftQuestion) -> None:
    for filho_id in pai.compositeFields:
        draft.questions.pop(filho_id, None)
        for s in draft.sections:
            if filho_id in s.questions:
                s.questions.remove(filho_id)
    pai.compositeFields = []


def _inserir_na_secao(draft: Draft, secao: DraftSection, pergunta: DraftQuestion, posicao: Optional[int] = None) -> None:
    """Insere a pergunta (e seus subcampos logo depois) na seção.

    `posicao` conta só perguntas de topo (0 = primeira); None = no fim.
    """
    ids = [pergunta.id, *pergunta.compositeFields]
    topo = [i for i, qid in enumerate(secao.questions) if qid in draft.questions and not draft.questions[qid].parentItem]
    if posicao is None or posicao >= len(topo):
        secao.questions.extend(ids)
    else:
        idx = topo[max(0, posicao)]
        secao.questions[idx:idx] = ids


# ==============================================================================
# OPERAÇÕES
# ==============================================================================
def _op_set_form_name(draft: Draft, op: Dict[str, Any]) -> OpResult:
    nome = limpar_titulo(op.get("name") or op.get("title"))
    if not (NOME_FORM_MIN <= len(nome) <= NOME_FORM_MAX):
        return OpResult(op="set_form_name", ok=False, detalhe=f"o nome deve ter entre {NOME_FORM_MIN} e {NOME_FORM_MAX} caracteres")
    draft.form_name = nome
    return OpResult(op="set_form_name", ok=True, detalhe=nome)


def _garantir_secao(draft: Draft, titulo: str) -> DraftSection:
    existente = _secao_por_titulo(draft, titulo)
    if existente:
        return existente
    secao = DraftSection(id=_id_unico(f"sec_{slugify(titulo)}", {s.id for s in draft.sections}), title=titulo)
    draft.sections.append(secao)
    return secao


def _op_add_section(draft: Draft, op: Dict[str, Any]) -> OpResult:
    titulo = limpar_titulo(op.get("title"))
    if len(titulo) < 2:
        return OpResult(op="add_section", ok=False, detalhe="título de seção vazio")
    if _secao_por_titulo(draft, titulo):
        return OpResult(op="add_section", ok=False, detalhe=f"a seção '{titulo}' já existe")
    secao = _garantir_secao(draft, titulo)
    return OpResult(op="add_section", ok=True, id=secao.id, detalhe=titulo)


def _op_rename_section(draft: Draft, op: Dict[str, Any]) -> OpResult:
    secao = _secao(draft, op.get("section_id"))
    titulo = limpar_titulo(op.get("title"))
    if not secao:
        return OpResult(op="rename_section", ok=False, detalhe="seção não encontrada")
    outra = _secao_por_titulo(draft, titulo)
    if len(titulo) < 2 or (outra and outra.id != secao.id):
        return OpResult(op="rename_section", ok=False, detalhe="título inválido ou já usado")
    secao.title = titulo
    return OpResult(op="rename_section", ok=True, id=secao.id, detalhe=titulo)


def _op_remove_section(draft: Draft, op: Dict[str, Any]) -> OpResult:
    secao = _secao(draft, op.get("section_id"))
    if not secao:
        return OpResult(op="remove_section", ok=False, detalhe="seção não encontrada")
    for qid in secao.questions:
        draft.questions.pop(qid, None)
    draft.sections.remove(secao)
    return OpResult(op="remove_section", ok=True, id=secao.id, detalhe=secao.title)


def _op_add_question(draft: Draft, op: Dict[str, Any]) -> OpResult:
    titulo = limpar_titulo(op.get("title"))
    duplicada = _pergunta_duplicada(draft, titulo)
    if duplicada:
        return OpResult(op="add_question", ok=False, id=duplicada, detalhe=f"a pergunta '{titulo}' já existe")

    secao = _secao(draft, op.get("section_id"))
    if not secao and op.get("section_title"):
        secao = _garantir_secao(draft, limpar_titulo(op["section_title"]))
    if not secao:
        secao = draft.sections[-1] if draft.sections else _garantir_secao(draft, SECAO_PADRAO)

    tipo = _inferir_tipo(op)
    pergunta = DraftQuestion(
        id=_id_unico(f"q_{slugify(titulo)}", draft.questions),
        title=titulo,
        type=tipo,
        options=_montar_opcoes(op.get("options")) if tipo in ("ESTIMULADA", "MULTIPLA") else [],
        inputFormat=(normalizar_formato(op.get("input_format")) or "texto") if tipo == "ABERTA" else None,
        required=bool(op.get("required", False)),
    )
    if tipo == "COMPOSTA":
        ids, erro = _criar_subcampos(draft, pergunta, op.get("sub_fields") or [])
        if erro:
            return OpResult(op="add_question", ok=False, detalhe=erro)
        pergunta.compositeFields = ids

    erro = validar_pergunta(pergunta)
    if erro:
        return OpResult(op="add_question", ok=False, detalhe=f"'{titulo}': {erro}")

    draft.questions[pergunta.id] = pergunta
    _inserir_na_secao(draft, secao, pergunta)
    return OpResult(op="add_question", ok=True, id=pergunta.id, detalhe=titulo)


def _op_update_question(draft: Draft, op: Dict[str, Any]) -> OpResult:
    # Roda sobre uma cópia (ver aplicar_ops): pode alterar o rascunho e falhar depois.
    atual = draft.questions.get(op.get("id"))
    if not atual:
        return OpResult(op="update_question", ok=False, detalhe="pergunta não encontrada")

    q = atual.model_copy(deep=True)
    if op.get("title"):
        titulo = limpar_titulo(op["title"])
        if not q.parentItem and _pergunta_duplicada(draft, titulo, ignorar_id=q.id):
            return OpResult(op="update_question", ok=False, id=q.id, detalhe=f"a pergunta '{titulo}' já existe")
        q.title = titulo
    if "required" in op:
        q.required = bool(op["required"])

    if op.get("type") is not None or op.get("options") or op.get("sub_fields"):
        q.type = _inferir_tipo(op, q.type)
    if q.parentItem and q.type != "ABERTA":
        return OpResult(op="update_question", ok=False, id=q.id, detalhe="subcampos precisam ser perguntas abertas")

    if q.type in ("ESTIMULADA", "MULTIPLA"):
        if op.get("options"):
            q.options = _montar_opcoes(op["options"])
        q.inputFormat = None
    else:
        q.options = []
    if q.type == "ABERTA":
        q.inputFormat = normalizar_formato(op.get("input_format")) or q.inputFormat or "texto"
    elif q.type == "COMPOSTA":
        q.inputFormat = None

    recriar_subcampos = q.type == "COMPOSTA" and bool(op.get("sub_fields"))
    if atual.compositeFields and (q.type != "COMPOSTA" or recriar_subcampos):
        _remover_subcampos(draft, q)
    if recriar_subcampos:
        ids, erro = _criar_subcampos(draft, q, op["sub_fields"])
        if erro:
            return OpResult(op="update_question", ok=False, id=q.id, detalhe=erro)
        q.compositeFields = ids
        secao = _secao_da_pergunta(draft, q.id)
        if secao:
            pos = secao.questions.index(q.id) + 1
            secao.questions[pos:pos] = ids

    erro = validar_pergunta(q)
    if erro:
        return OpResult(op="update_question", ok=False, id=q.id, detalhe=f"'{q.title}': {erro}")
    draft.questions[q.id] = q
    return OpResult(op="update_question", ok=True, id=q.id, detalhe=q.title)


def _op_remove_question(draft: Draft, op: Dict[str, Any]) -> OpResult:
    q = draft.questions.get(op.get("id"))
    if not q:
        return OpResult(op="remove_question", ok=False, detalhe="pergunta não encontrada")
    if q.parentItem:
        pai = draft.questions.get(q.parentItem)
        if pai and pai.compositeFields == [q.id]:
            return OpResult(op="remove_question", ok=False, id=q.id, detalhe=f"'{pai.title}' ficaria sem subcampos; remova a pergunta composta")
        if pai:
            pai.compositeFields.remove(q.id)
    _remover_subcampos(draft, q)
    for s in draft.sections:
        if q.id in s.questions:
            s.questions.remove(q.id)
    del draft.questions[q.id]
    return OpResult(op="remove_question", ok=True, id=q.id, detalhe=q.title)


def _op_move_question(draft: Draft, op: Dict[str, Any]) -> OpResult:
    q = draft.questions.get(op.get("id"))
    destino = _secao(draft, op.get("section_id"))
    if not q or q.parentItem:
        return OpResult(op="move_question", ok=False, detalhe="pergunta não encontrada (ou é um subcampo)")
    if not destino:
        return OpResult(op="move_question", ok=False, detalhe="seção não encontrada")
    ids = [q.id, *q.compositeFields]
    for s in draft.sections:
        s.questions = [i for i in s.questions if i not in ids]
    posicao = op.get("position")
    _inserir_na_secao(draft, destino, q, int(posicao) if isinstance(posicao, (int, float)) else None)
    return OpResult(op="move_question", ok=True, id=q.id, detalhe=destino.title)


def _op_mark_ready(draft: Draft, op: Dict[str, Any]) -> OpResult:
    problemas = validar_para_finalizar(draft)
    if problemas:
        return OpResult(op="mark_ready", ok=False, detalhe="; ".join(problemas))
    draft.ready = True
    return OpResult(op="mark_ready", ok=True)


OPERACOES = {
    "set_form_name": _op_set_form_name,
    "add_section": _op_add_section,
    "rename_section": _op_rename_section,
    "remove_section": _op_remove_section,
    "add_question": _op_add_question,
    "update_question": _op_update_question,
    "remove_question": _op_remove_question,
    "move_question": _op_move_question,
    "mark_ready": _op_mark_ready,
}

# Operações que mudam a estrutura tiram o rascunho do estado "pronto para revisão"
OPS_ESTRUTURAIS = set(OPERACOES) - {"mark_ready"}


def aplicar_ops(draft: Draft, ops: List[Dict[str, Any]]) -> Tuple[Draft, List[OpResult]]:
    """Aplica as operações em ordem; cada uma é atômica (falhou, não altera nada)."""
    novo = draft.model_copy(deep=True)
    resultados: List[OpResult] = []
    for op in ops or []:
        if not isinstance(op, dict):
            continue
        nome = str(op.get("op") or "").strip()
        handler = OPERACOES.get(nome)
        if not handler:
            resultados.append(OpResult(op=nome or "?", ok=False, detalhe="operação desconhecida"))
            continue
        tentativa = novo.model_copy(deep=True)
        try:
            resultado = handler(tentativa, op)
        except Exception as exc:  # entrada malformada da LLM nunca derruba o turno
            resultado = OpResult(op=nome, ok=False, detalhe=f"operação inválida: {exc}")
        if resultado.ok:
            novo = tentativa
            if nome in OPS_ESTRUTURAIS:
                novo.ready = False
        resultados.append(resultado)
    return novo, resultados


# ==============================================================================
# FINALIZAÇÃO E REPRESENTAÇÕES
# ==============================================================================
def validar_para_finalizar(draft: Draft) -> List[str]:
    problemas = []
    if not draft.form_name:
        problemas.append("o formulário ainda não tem nome")
    if not any(not q.parentItem for q in draft.questions.values()):
        problemas.append("o formulário não tem nenhuma pergunta")
    for q in draft.questions.values():
        erro = validar_pergunta(q)
        if erro:
            problemas.append(f"'{q.title}': {erro}")
    return problemas


def draft_para_secoes_persistencia(draft: Draft, prefixo: str) -> List[Dict[str, Any]]:
    """Converte o rascunho no formato de persistir_formulario, com ids globais únicos."""
    mapa = {qid: f"q_{prefixo}_{qid[2:]}" for qid in draft.questions}
    secoes = []
    for s in draft.sections:
        perguntas = []
        for qid in s.questions:
            q = draft.questions.get(qid)
            if not q:
                continue
            perguntas.append({
                "_id": mapa[qid],
                "title": q.title,
                "type": q.type,
                "required": q.required,
                "placeholder": "",
                "options": [o.model_dump() for o in q.options],
                "parentItem": mapa.get(q.parentItem, ""),
                "compositeFields": [mapa[c] for c in q.compositeFields if c in mapa],
                "inputFormat": q.inputFormat,
            })
        if perguntas:
            secoes.append({"_id": f"sec_{prefixo}_{s.id[4:]}", "title": s.title, "questions": perguntas})
    return secoes


def _descrever_pergunta(q: DraftQuestion, draft: Draft) -> str:
    obrig = ", obrigatória" if q.required else ""
    if q.type in ("ESTIMULADA", "MULTIPLA"):
        rotulo = "escolha única" if q.type == "ESTIMULADA" else "múltipla escolha"
        detalhe = f"{rotulo}: " + " | ".join(o.label for o in q.options)
    elif q.type == "COMPOSTA":
        filhos = [draft.questions[c] for c in q.compositeFields if c in draft.questions]
        detalhe = "composta: " + ", ".join(f"[{f.id}] {f.title}" for f in filhos)
    else:
        detalhe = f"aberta, {q.inputFormat or 'texto'}"
    return f'[{q.id}] "{q.title}" ({detalhe}{obrig})'


def draft_para_prompt(draft: Draft) -> str:
    """Resumo compacto do rascunho, injetado no prompt a cada turno (memória de longo prazo)."""
    linhas = [f"Nome do formulário: {draft.form_name or '(ainda não definido)'}"]
    if not draft.sections:
        linhas.append("(nenhuma seção ou pergunta ainda)")
    for s in draft.sections:
        linhas.append(f'Seção [{s.id}] "{s.title}":')
        topo = [draft.questions[q] for q in s.questions if q in draft.questions and not draft.questions[q].parentItem]
        if not topo:
            linhas.append("  (vazia)")
        for q in topo:
            linhas.append(f"  - {_descrever_pergunta(q, draft)}")
    return "\n".join(linhas)


def contar_perguntas(draft: Draft) -> int:
    return sum(1 for q in draft.questions.values() if not q.parentItem)
