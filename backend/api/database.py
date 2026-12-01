from pymongo import MongoClient
from .config import MONGO_URI, MONGO_DB_NAME

client = MongoClient(MONGO_URI)
db = client[MONGO_DB_NAME]


def criar_indices():
    """Cria os índices usados pelo soft delete (idempotente)."""
    db.forms.create_index([("deletedAt", 1)], name="forms_deletedAt")
    db.submissions.create_index([("deletedAt", 1)], name="submissions_deletedAt")
    db.submissions.create_index([("formId", 1)], name="submissions_formId")

    # Submissões excluídas são apagadas de vez pelo MongoDB quando purgeAt passa
    # (o monitor de TTL roda a cada ~60 s). Formulários, seções e perguntas não
    # têm TTL de propósito: submissões antigas continuam apontando para eles.
    db.submissions.create_index(
        [("purgeAt", 1)], expireAfterSeconds=0, name="submissions_purgeAt_ttl"
    )
