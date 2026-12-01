from datetime import datetime, timedelta, timezone

import pytest

API = "/api/v1"


def criar_form_completo(client, db, form_id="form_001"):
    """form → sec_a (q_a1, COMPOSTA q_comp[q_c1, q_c2]) → subseção sec_sub (q_sub1)."""
    assert client.post(f"{API}/forms", json={
        "id": form_id, "name": "Anamnese", "sections": [],
        "metadata": {"version": "1.0", "active": True},
    }).status_code == 201
    assert client.post(f"{API}/forms/{form_id}/sections", json={
        "id": "sec_a", "title": "Geral", "subSections": [], "questions": [], "tags": [],
    }).status_code == 201

    for qid in ("q_a1", "q_c1", "q_c2"):
        r = client.post(f"{API}/sections/sec_a/questions", json={
            "id": qid, "title": f"Pergunta {qid}", "type": "ABERTA",
            "options": [], "compositeFields": [],
        })
        assert r.status_code == 201, r.text
    r = client.post(f"{API}/sections/sec_a/questions", json={
        "id": "q_comp", "title": "Pressão arterial", "type": "COMPOSTA",
        "options": [], "compositeFields": ["q_c1", "q_c2"],
    })
    assert r.status_code == 201, r.text

    # Não há endpoint de subseção no main: grava direto, como o seed faz.
    db.sections.insert_one({"_id": "sec_sub", "title": "Sub", "parentItem": "sec_a",
                            "subSections": [], "questions": ["q_sub1"], "tags": []})
    db.questions.insert_one({"_id": "q_sub1", "parentItem": "sec_sub", "title": "Sub pergunta",
                             "type": "ABERTA", "options": [], "compositeFields": []})
    db.sections.update_one({"_id": "sec_a"}, {"$push": {"subSections": "sec_sub"}})


TODOS_ITENS = {
    "sections": ["sec_a", "sec_sub"],
    "questions": ["q_a1", "q_c1", "q_c2", "q_comp", "q_sub1"],
}


def estado(db):
    return {
        nome: {d["_id"]: (d.get("deletedAt") is not None, d.get("deletedByCascade"))
               for d in db[nome].find()}
        for nome in ("forms", "sections", "questions")
    }


# ---------- cascata ----------

def test_excluir_form_cascateia_e_esconde(client, db):
    criar_form_completo(client, db)

    r = client.delete(f"{API}/forms/form_001")
    assert r.status_code == 200

    for colecao, ids in TODOS_ITENS.items():
        for doc in db[colecao].find({"_id": {"$in": ids}}):
            assert doc["deletedAt"] is not None, doc["_id"]
            assert doc["deletedByCascade"] == "form_001"
            assert doc["purgeAt"] > doc["deletedAt"]
    form = db.forms.find_one({"_id": "form_001"})
    assert form["deletedAt"] is not None and "deletedByCascade" not in form

    assert client.get(f"{API}/forms").json()["forms"] == []
    assert client.get(f"{API}/forms/form_001").status_code == 404
    assert client.get(f"{API}/forms/form_001/sections").status_code == 404
    assert client.get(f"{API}/sections/sec_a/questions").status_code == 404
    assert client.get(f"{API}/questions/q_a1").status_code == 404

    excluidos = client.get(f"{API}/forms", params={"include_deleted": True}).json()["forms"]
    assert [f["_id"] for f in excluidos] == ["form_001"]
    assert excluidos[0]["deletedAt"] is not None
    # Conta o que caiu junto com o form: q_a1, q_comp (subcampos não contam), q_sub1.
    assert excluidos[0]["questionCount"] == 3


def test_excluir_form_e_idempotente(client, db):
    criar_form_completo(client, db)
    assert client.delete(f"{API}/forms/form_001").status_code == 200
    antes = db.forms.find_one({"_id": "form_001"})["deletedAt"]
    assert client.delete(f"{API}/forms/form_001").status_code == 200
    assert db.forms.find_one({"_id": "form_001"})["deletedAt"] == antes
    assert client.delete(f"{API}/forms/form_999").status_code == 404


def test_cascada_recusa_secao_compartilhada_sem_alterar_nada(client, db):
    criar_form_completo(client, db)
    db.forms.insert_one({"_id": "form_002", "name": "Outro", "sections": ["sec_sub"],
                         "metadata": {"version": "1.0", "active": True}})
    antes = estado(db)

    r = client.delete(f"{API}/forms/form_001")
    assert r.status_code == 409
    assert "form_002" in r.json()["detail"]
    assert estado(db) == antes


def test_falha_no_meio_da_cascata_desfaz_tudo(client, db, monkeypatch):
    """Prova a transação: um erro depois de excluir as perguntas não deixa rastro."""
    criar_form_completo(client, db)
    antes = estado(db)

    from api.database import db as database
    original = type(database.sections).update_many

    def falha(self, *args, **kwargs):
        if self.name == "sections":
            raise RuntimeError("falha simulada")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(type(database.sections), "update_many", falha)
    with pytest.raises(RuntimeError):
        client.delete(f"{API}/forms/form_001")
    monkeypatch.undo()

    assert estado(db) == antes


# ---------- restauração ----------

def test_restaurar_form_traz_so_o_que_a_cascata_excluiu(client, db):
    criar_form_completo(client, db)
    # q_a1 excluída individualmente antes do form
    assert client.delete(f"{API}/questions/q_a1").status_code == 200
    assert client.delete(f"{API}/forms/form_001").status_code == 200
    assert db.questions.find_one({"_id": "q_a1"}).get("deletedByCascade") is None

    r = client.post(f"{API}/forms/form_001/restore")
    assert r.status_code == 200

    depois = estado(db)
    assert depois["forms"]["form_001"] == (False, None)
    assert depois["sections"] == {"sec_a": (False, None), "sec_sub": (False, None)}
    assert depois["questions"]["q_a1"] == (True, None)
    for qid in ("q_c1", "q_c2", "q_comp", "q_sub1"):
        assert depois["questions"][qid] == (False, None)

    ids = [q["_id"] for q in client.get(f"{API}/sections/sec_a/questions").json()["questions"]]
    assert ids == ["q_c1", "q_c2", "q_comp"]
    assert client.post(f"{API}/forms/form_001/restore").json()["mensagem"] == "Formulário já está ativo"


def test_item_da_cascata_so_volta_pelo_form(client, db):
    criar_form_completo(client, db)
    client.delete(f"{API}/forms/form_001")
    assert client.post(f"{API}/sections/sec_a/restore").status_code == 409
    assert client.post(f"{API}/questions/q_a1/restore").status_code == 409


def test_restauracao_apos_prazo_e_recusada(client, db):
    criar_form_completo(client, db)
    client.delete(f"{API}/forms/form_001")
    db.forms.update_one({"_id": "form_001"},
                        {"$set": {"purgeAt": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    r = client.post(f"{API}/forms/form_001/restore")
    assert r.status_code == 409
    assert "expirado" in r.json()["detail"]


def test_restaurar_pergunta_exige_secao_ativa(client, db):
    criar_form_completo(client, db)
    client.delete(f"{API}/questions/q_sub1")
    client.delete(f"{API}/sections/sec_sub")
    assert client.post(f"{API}/questions/q_sub1/restore").status_code == 409
    assert client.post(f"{API}/sections/sec_sub/restore").status_code == 200
    assert client.post(f"{API}/questions/q_sub1/restore").status_code == 200


# ---------- regras de seção e pergunta ----------

def test_secao_so_e_excluida_sem_filhos_ativos(client, db):
    criar_form_completo(client, db)
    assert client.delete(f"{API}/sections/sec_sub").status_code == 400
    assert client.delete(f"{API}/questions/q_sub1").status_code == 200
    # A pergunta excluída continua em sec_sub.questions, mas não bloqueia mais.
    assert client.delete(f"{API}/sections/sec_sub").status_code == 200


def test_subcampo_de_composta_ativa_nao_e_excluido(client, db):
    criar_form_completo(client, db)
    r = client.delete(f"{API}/questions/q_c1")
    assert r.status_code == 409 and "q_comp" in r.json()["detail"]
    assert client.delete(f"{API}/questions/q_comp").status_code == 200
    assert client.delete(f"{API}/questions/q_c1").status_code == 200


def test_itens_excluidos_nao_sao_editados_nem_recebem_filhos(client, db):
    criar_form_completo(client, db)
    client.delete(f"{API}/forms/form_001")
    r = client.put(f"{API}/forms/form_001", json={
        "name": "Novo nome", "sections": ["sec_a"], "metadata": {"version": "1.1", "active": True}})
    assert r.status_code == 409
    r = client.post(f"{API}/forms/form_001/sections", json={
        "id": "sec_nova", "title": "Nova", "subSections": [], "questions": [], "tags": []})
    assert r.status_code == 409
    r = client.post(f"{API}/sections/sec_a/questions", json={
        "id": "q_nova", "title": "Nova pergunta", "type": "ABERTA", "options": [], "compositeFields": []})
    assert r.status_code == 409
    r = client.put(f"{API}/questions/q_a1", json={
        "title": "Editada", "type": "ABERTA", "options": [], "compositeFields": []})
    assert r.status_code == 409


# ---------- formulários do Assis / Vision (id UUID, parentItem vazio) ----------

def test_form_com_uuid_e_parent_item_vazio(client, db):
    """Formato gravado por persistir_formulario no vision-engine."""
    form_id = "3f2a1c9e-5b7d-4e8f-9a0b-1c2d3e4f5a6b"
    db.forms.insert_one({"_id": form_id, "name": "Assis", "sections": ["sec_3f2a1c9e_1"],
                         "metadata": {"version": "1.0", "active": True}})
    db.sections.insert_one({"_id": "sec_3f2a1c9e_1", "form_id": form_id, "title": "Geral",
                            "parentItem": "", "subSections": [], "tags": [],
                            "questions": ["q_3f2a1c9e_1", "q_3f2a1c9e_2"]})
    db.questions.insert_many([
        {"_id": "q_3f2a1c9e_1", "section_id": "sec_3f2a1c9e_1", "parentItem": "",
         "title": "Queixa", "type": "ABERTA", "options": [], "compositeFields": []},
        # subcampo apontando para a composta via parentItem, sem estar listado na seção
        {"_id": "q_3f2a1c9e_2", "section_id": "sec_3f2a1c9e_1", "parentItem": "",
         "title": "PA", "type": "COMPOSTA", "options": [], "compositeFields": ["q_3f2a1c9e_3"]},
        {"_id": "q_3f2a1c9e_3", "section_id": "sec_3f2a1c9e_1", "parentItem": "q_3f2a1c9e_2",
         "title": "Sistólica", "type": "ABERTA", "options": [], "compositeFields": []},
    ])

    r = client.post(f"{API}/sections/sec_3f2a1c9e_1/questions", json={
        "id": "q_nova", "title": "Nova pergunta", "type": "ABERTA", "options": [], "compositeFields": []})
    assert r.status_code == 201, r.text
    assert client.delete(f"{API}/questions/q_nova").status_code == 200
    assert client.post(f"{API}/questions/q_nova/restore").status_code == 200

    assert client.delete(f"{API}/forms/{form_id}").status_code == 200
    cascata = {d["_id"] for d in db.questions.find({"deletedByCascade": form_id})}
    assert cascata == {"q_3f2a1c9e_1", "q_3f2a1c9e_2", "q_3f2a1c9e_3", "q_nova"}

    assert client.post(f"{API}/forms/{form_id}/restore").status_code == 200
    assert db.questions.count_documents({"deletedAt": {"$ne": None}}) == 0
    secoes = client.get(f"{API}/forms/{form_id}/sections").json()["sections"]
    assert [s["_id"] for s in secoes] == ["sec_3f2a1c9e_1"]


# ---------- submissões ----------

def test_submissao_soft_delete_e_restore(client, db):
    criar_form_completo(client, db)
    sid = client.post(f"{API}/submissions", json={"formId": "form_001"}).json()["_id"]

    assert client.delete(f"{API}/submissions/{sid}").status_code == 200
    assert client.get(f"{API}/submissions/{sid}").status_code == 404
    assert client.get(f"{API}/submissions").json()["submissions"] == []
    excluidas = client.get(f"{API}/submissions", params={"include_deleted": True}).json()["submissions"]
    assert [s["_id"] for s in excluidas] == [sid] and excluidas[0]["purgeAt"] is not None

    assert client.post(f"{API}/submissions/{sid}/restore").status_code == 200
    assert client.get(f"{API}/submissions/{sid}").json()["deletedAt"] is None


def test_excluir_form_preserva_submissoes_e_recusa_novas(client, db):
    criar_form_completo(client, db)
    sid = client.post(f"{API}/submissions", json={"formId": "form_001"}).json()["_id"]
    client.delete(f"{API}/forms/form_001")

    assert client.get(f"{API}/submissions/{sid}").status_code == 200
    assert client.post(f"{API}/submissions", json={"formId": "form_001"}).status_code == 409


def test_indices_criados_no_startup(client, db):
    ttl = db.submissions.index_information()["submissions_purgeAt_ttl"]
    assert ttl["expireAfterSeconds"] == 0
    assert "forms_deletedAt" in db.forms.index_information()
    assert not any("expireAfterSeconds" in i for i in db.forms.index_information().values())
