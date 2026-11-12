"""Preparação de anexos (imagem, PDF, CSV) para envio à LLM multimodal."""
import base64
import io
from typing import List, Tuple

from PIL import Image
from pypdf import PdfReader

EXTENSOES_IMAGEM = {"png", "jpg", "jpeg", "webp"}


def otimizar_imagem_base64(conteudo_bytes: bytes, max_dim: int = 768) -> str:
    """Redimensiona a imagem para no máximo max_dim px mantendo proporção e converte para JPEG RGB."""
    try:
        img = Image.open(io.BytesIO(conteudo_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        if max(img.width, img.height) > max_dim:
            img.thumbnail((max_dim, max_dim))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        return base64.b64encode(conteudo_bytes).decode("utf-8")


def preparar_anexo(conteudo: bytes, nome_arquivo: str) -> Tuple[List[str], str]:
    """Devolve (imagens em base64, texto extra) prontos para a mensagem da LLM."""
    extensao = nome_arquivo.lower().rsplit(".", 1)[-1] if "." in nome_arquivo else ""

    if extensao in EXTENSOES_IMAGEM:
        return [otimizar_imagem_base64(conteudo)], ""

    if extensao == "pdf":
        reader = PdfReader(io.BytesIO(conteudo))
        texto_pdf = "".join(p.extract_text() or "" for p in reader.pages)
        if not texto_pdf.strip():
            return [], ""  # PDF escaneado (só imagem) ou vazio
        return [], f"\n\n[CONTEÚDO EXTRAÍDO DO PDF]:\n{texto_pdf}"

    if extensao == "csv":
        return [], f"\n\n[CONTEÚDO EXTRAÍDO DO CSV]:\n{conteudo.decode('utf-8', errors='ignore')}"

    return [], ""
