"""Testes da API contra um MongoDB real.

Transações exigem replica set, então os testes não usam mongomock. Suba o Mongo
do docker-compose (ou qualquer replica set) e rode, a partir de backend/:

    MONGO_URI="mongodb://localhost:27017/?directConnection=true" python -m pytest api/tests

Cada execução usa um banco temporário próprio, apagado no final. Sem um replica
set acessível, os testes são pulados.
"""

import os
import sys
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017/?directConnection=true")
os.environ["MONGO_DB_NAME"] = f"assis_test_{uuid.uuid4().hex[:8]}"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pymongo import MongoClient  # noqa: E402
from pymongo.errors import PyMongoError  # noqa: E402


def _replica_set_disponivel() -> bool:
    try:
        cliente = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=2000)
        return bool(cliente.admin.command("hello").get("setName"))
    except PyMongoError:
        return False


@pytest.fixture(scope="session")
def client():
    if not _replica_set_disponivel():
        pytest.skip("MongoDB em replica set indisponível em MONGO_URI")

    from fastapi.testclient import TestClient

    from api.database import client as mongo, db
    from api.main import app

    with TestClient(app) as test_client:  # dispara o lifespan (criação de índices)
        yield test_client
    mongo.drop_database(db.name)


@pytest.fixture
def db(client):
    from api.database import db as database

    for nome in ("forms", "sections", "questions", "submissions"):
        database[nome].delete_many({})
    return database
