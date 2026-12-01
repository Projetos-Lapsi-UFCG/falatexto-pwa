from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class SoftDeleteOut(BaseModel):
    """Campos de exclusão lógica expostos nas respostas (nulos em itens ativos)."""

    deletedAt: Optional[datetime] = None
    purgeAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None
