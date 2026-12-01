import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assis_draft import (  # noqa: E402
    Draft,
    aplicar_ops,
    contar_perguntas,
    draft_para_prompt,
    draft_para_secoes_persistencia,
    normalizar_titulo,
    validar_para_finalizar,
)


def _aplicar(draft, *ops):
    return aplicar_ops(draft, list(ops))


def test_normalizar_titulo_ignora_acentos_e_pontuacao():
    assert normalizar_titulo("  Pressão  Arterial: ") == normalizar_titulo("pressao arterial")


def test_nome_do_formulario():
    d, r = _aplicar(Draft(), {"op": "set_form_name", "name": "Avaliação pré-anestésica"})
    assert r[0].ok and d.form_name == "Avaliação pré-anestésica"
    d, r = _aplicar(d, {"op": "set_form_name", "name": "ab"})
    assert not r[0].ok and d.form_name == "Avaliação pré-anestésica"


def test_pergunta_duplicada_e_rejeitada():
    op = {"op": "add_question", "title": "Sexo", "type": "radio", "options": ["Feminino", "Masculino"]}
    d, r1 = _aplicar(Draft(), op)
    d, r2 = _aplicar(d, {**op, "title": "sexo:"})
    assert r1[0].ok and not r2[0].ok
    assert "já existe" in r2[0].detalhe
    assert contar_perguntas(d) == 1


def test_secao_padrao_e_ids_unicos():
    d, r = _aplicar(
        Draft(),
        {"op": "add_question", "title": "Nome completo"},
        {"op": "add_section", "title": "Sinais vitais"},
        {"op": "add_question", "title": "Nome completo!", "section_id": "sec_sinais_vitais"},
    )
    assert [x.ok for x in r] == [True, True, False]
    assert d.sections[0].title == "Geral"
    assert d.questions["q_nome_completo"].inputFormat == "texto"


def test_escolha_sem_opcoes_e_rejeitada():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Fumante", "type": "ESTIMULADA", "options": ["Sim"]})
    assert not r[0].ok and d.questions == {}


def test_opcoes_deduplicadas_com_value_slug():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Sintomas", "type": "MULTIPLA",
                              "options": ["Febre", "febre", {"label": "Dor de Cabeça"}]})
    q = d.questions[r[0].id]
    assert [(o.label, o.value) for o in q.options] == [("Febre", "febre"), ("Dor de Cabeça", "dor_de_cabeca")]


def test_composta_cria_subcampos_referenciados():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Pressão arterial",
                              "sub_fields": ["Sistólica", {"title": "Diastólica", "input_format": "numero"}]})
    pai = d.questions[r[0].id]
    assert pai.type == "COMPOSTA" and len(pai.compositeFields) == 2
    filhos = [d.questions[c] for c in pai.compositeFields]
    assert all(f.parentItem == pai.id and f.type == "ABERTA" for f in filhos)
    assert d.sections[0].questions == [pai.id, *pai.compositeFields]
    assert contar_perguntas(d) == 1


def test_remover_composta_remove_subcampos():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Endereço", "sub_fields": ["Rua", "Número"]})
    pai_id = r[0].id
    d, r = _aplicar(d, {"op": "remove_question", "id": pai_id})
    assert r[0].ok and d.questions == {} and d.sections[0].questions == []


def test_remover_subcampo_atualiza_pai_e_bloqueia_ultimo():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Endereço", "sub_fields": ["Rua", "Número"]})
    pai_id = r[0].id
    rua, numero = d.questions[pai_id].compositeFields
    d, r = _aplicar(d, {"op": "remove_question", "id": rua})
    assert r[0].ok and d.questions[pai_id].compositeFields == [numero]
    d, r = _aplicar(d, {"op": "remove_question", "id": numero})
    assert not r[0].ok


def test_update_troca_tipo_para_escolha():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Fumante"})
    qid = r[0].id
    d, r = _aplicar(d, {"op": "update_question", "id": qid, "options": ["Sim", "Não"]})
    q = d.questions[qid]
    assert r[0].ok and q.type == "ESTIMULADA" and q.inputFormat is None and len(q.options) == 2


def test_update_invalido_nao_altera():
    d, r = _aplicar(Draft(), {"op": "add_question", "title": "Fumante"})
    qid = r[0].id
    d2, r = _aplicar(d, {"op": "update_question", "id": qid, "type": "MULTIPLA"})
    assert not r[0].ok and d2.questions[qid].type == "ABERTA"


def test_move_question_para_posicao():
    d, _ = _aplicar(
        Draft(),
        {"op": "add_question", "title": "Primeira"},
        {"op": "add_question", "title": "Segunda", "sub_fields": ["Item A", "Item B"]},
        {"op": "move_question", "id": "q_segunda", "section_id": "sec_geral", "position": 0},
    )
    assert d.sections[0].questions[:1] == ["q_segunda"]
    assert d.sections[0].questions[-1] == "q_primeira"


def test_op_desconhecida_ou_malformada_nao_quebra():
    d, r = _aplicar(Draft(), {"op": "explodir"}, "lixo", {"op": "add_question", "title": None})
    assert [x.ok for x in r] == [False, False]
    assert d.questions == {}


def test_finalizacao_exige_nome_e_pergunta():
    assert len(validar_para_finalizar(Draft())) == 2
    d, r = _aplicar(Draft(), {"op": "mark_ready"})
    assert not r[0].ok and not d.ready


def test_ready_volta_a_false_apos_mudanca():
    d, _ = _aplicar(Draft(), {"op": "set_form_name", "name": "Ficha"}, {"op": "add_question", "title": "Nome"},
                    {"op": "mark_ready"})
    assert d.ready
    d, _ = _aplicar(d, {"op": "add_question", "title": "Idade", "input_format": "numero"})
    assert not d.ready


def test_persistencia_remapeia_ids():
    d, _ = _aplicar(Draft(), {"op": "set_form_name", "name": "Ficha"},
                    {"op": "add_question", "title": "Pressão", "sub_fields": ["Sistólica", "Diastólica"]},
                    {"op": "add_section", "title": "Vazia"})
    secoes = draft_para_secoes_persistencia(d, "abc123")
    assert len(secoes) == 1  # seção vazia descartada
    pai, *filhos = secoes[0]["questions"]
    assert pai["_id"] == "q_abc123_pressao"
    assert pai["compositeFields"] == [f["_id"] for f in filhos]
    assert all(f["parentItem"] == pai["_id"] for f in filhos)


def test_prompt_lista_ids_e_tipos():
    d, _ = _aplicar(Draft(), {"op": "add_question", "title": "Sexo", "options": ["F", "M"]})
    texto = draft_para_prompt(d)
    assert "[q_sexo]" in texto and "escolha única: F | M" in texto
