"""Fluxo do chat com LLM e MongoDB falsos (sem Ollama/Mongo reais)."""
import json
import os
import sys

import mongomock
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import recursos  # noqa: E402

recursos.db = mongomock.MongoClient()["assis_db"]

import assis_chat  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class FakeLLM:
    def __init__(self):
        self.ops_por_turno = []

    def chat(self, model, messages, options=None, format=None, stream=False):
        if stream:
            return iter([{"message": {"content": "Certo! "}}, {"message": {"content": "Próxima pergunta?"}}])
        ops = self.ops_por_turno.pop(0) if self.ops_por_turno else []
        return {"message": {"content": json.dumps({"ops": ops})}}


@pytest.fixture
def ctx(monkeypatch):
    llm = FakeLLM()
    db = mongomock.MongoClient()["assis_db"]
    monkeypatch.setattr(assis_chat, "client", llm)
    monkeypatch.setattr(assis_chat, "db", db)
    monkeypatch.setattr(assis_chat, "colecao", db["assis_chat_sessions"])
    app = FastAPI()
    app.include_router(assis_chat.router, prefix="/api/v1")
    return TestClient(app), llm, db


def _png():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, format="PNG")
    return buf.getvalue()


def _eventos(resposta):
    eventos = []
    for bloco in resposta.text.strip().split("\n\n"):
        linhas = dict(l.split(": ", 1) for l in bloco.splitlines())
        eventos.append((linhas["event"], json.loads(linhas["data"])))
    return eventos


def test_fluxo_completo(ctx):
    http, llm, db = ctx
    s = http.post("/api/v1/assis-chat/sessions").json()
    sid = s["id_sessao"]
    assert s["stage"] == "naming" and s["mensagens"][0]["role"] == "assistant"

    # Turno 1: resposta curta sem op vira o nome (rede de segurança)
    r = http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens", data={"texto": "Ficha de admissão"})
    ev = _eventos(r)
    nomes = [e for e, _ in ev]
    assert nomes[0] == "user_message" and nomes[-1] == "done" and "token" in nomes
    draft_ev = next(d for e, d in ev if e == "draft")
    assert draft_ev["draft"]["form_name"] == "Ficha de admissão" and draft_ev["stage"] == "collecting"

    # Turno 2: pergunta adicionada; turno 3: duplicada rejeitada
    op = {"op": "add_question", "title": "Sexo", "options": ["Feminino", "Masculino"]}
    llm.ops_por_turno = [[op], [op]]
    http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens", data={"texto": "sexo feminino ou masculino"})
    ev = _eventos(http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens", data={"texto": "de novo sexo"}))
    resultados = next(d for e, d in ev if e == "ops")["resultados"]
    assert resultados[0]["ok"] is False

    s = http.get(f"/api/v1/assis-chat/sessions/{sid}").json()
    assert len(s["draft"]["questions"]) == 1 and s["pode_finalizar"]
    assert len(s["mensagens"]) == 7  # saudação + 3 x (usuário + assis)

    f = http.post(f"/api/v1/assis-chat/sessions/{sid}/finalizar").json()
    form = db.forms.find_one({"_id": f["form_id"]})
    assert form["name"] == "Ficha de admissão"
    q = db.questions.find_one({"form_id": f["form_id"]})
    assert q["type"] == "ESTIMULADA" and len(q["options"]) == 2
    assert f["sessao"]["stage"] == "finalized"

    r = http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens", data={"texto": "mais uma"})
    assert r.status_code == 409


def test_anexo_vira_pendente_e_aceite_parcial(ctx):
    http, llm, _ = ctx
    sid = http.post("/api/v1/assis-chat/sessions").json()["id_sessao"]
    llm.ops_por_turno = [[{"op": "set_form_name", "name": "Anamnese"}],
                         [{"op": "add_question", "title": "Nome completo"},
                          {"op": "add_question", "title": "Idade", "input_format": "numero"},
                          {"op": "add_question", "title": "Fumante", "type": "ESTIMULADA"}]]  # inválida
    http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens", data={"texto": "Anamnese"})
    ev = _eventos(http.post(
        f"/api/v1/assis-chat/sessions/{sid}/mensagens",
        files={"arquivo": ("ficha.png", _png(), "image/png")},
    ))
    pendente = next(d for e, d in ev if e == "ops")["pendente"]
    assert len(pendente["ops"]) == 2  # inválida filtrada antes de chegar ao usuário

    r = http.post(f"/api/v1/assis-chat/sessions/{sid}/pendentes/{pendente['id']}",
                  json={"acao": "aceitar", "indices": [1]}).json()
    titulos = [q["title"] for q in r["sessao"]["draft"]["questions"].values()]
    assert titulos == ["Idade"] and r["sessao"]["pendentes"] == []


def test_pdf_ilegivel_vira_aviso(ctx):
    http, _, _ = ctx
    sid = http.post("/api/v1/assis-chat/sessions").json()["id_sessao"]
    ev = _eventos(http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens",
                            files={"arquivo": ("x.pdf", b"%PDF-1.4 corrompido", "application/pdf")}))
    nomes = [e for e, _ in ev]
    assert "error" not in nomes and nomes[-1] == "done"
    assert next(d for e, d in ev if e == "ops")["pendente"] is None


def test_anexo_tipo_invalido(ctx):
    http, _, _ = ctx
    sid = http.post("/api/v1/assis-chat/sessions").json()["id_sessao"]
    r = http.post(f"/api/v1/assis-chat/sessions/{sid}/mensagens",
                  files={"arquivo": ("x.txt", b"oi", "text/plain")})
    assert r.status_code == 415


def test_patch_draft(ctx):
    http, _, _ = ctx
    sid = http.post("/api/v1/assis-chat/sessions").json()["id_sessao"]
    r = http.patch(f"/api/v1/assis-chat/sessions/{sid}/draft",
                   json={"ops": [{"op": "add_question", "title": "Peso", "input_format": "numero"},
                                 {"op": "remove_question", "id": "q_peso"}]}).json()
    assert [x["ok"] for x in r["resultados"]] == [True, True]
    assert r["sessao"]["draft"]["questions"] == {}
