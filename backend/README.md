# Backend — Fala-Texto PWA

FastAPI + MongoDB backend for the Fala-Texto clinical documentation system.

API docs available at: `http://localhost:8000/docs`

---

## Subir com Docker Compose

```bash
# A partir da raiz do repositório (falatexto-pwa/)
docker compose -f backend/docker-compose.backend.yml up -d
```

| Serviço         | Porta  |
|-----------------|--------|
| API (FastAPI)   | 8000   |
| MongoDB         | 27017  |

### Logs e encerramento

```bash
docker compose -f backend/docker-compose.backend.yml logs -f
docker compose -f backend/docker-compose.backend.yml down
```

---

## Soft Delete

Formulários, seções, perguntas e submissões usam exclusão lógica: o `DELETE` não apaga o documento, apenas o marca com

- `deletedAt`: instante da exclusão (UTC);
- `purgeAt`: fim do prazo de restauração (`deletedAt` + `SOFT_DELETE_RETENTION_DAYS`, padrão **90 dias**);
- `updatedAt`: instante da última alteração.

Itens excluídos somem das listagens e buscas. `GET /forms` e `GET /submissions` aceitam `include_deleted=true` para listá-los. Itens excluídos não podem ser editados nem receber filhos; restaure-os antes. O `DELETE` é idempotente.

**Cascata.** Excluir um formulário exclui, na mesma transação, suas seções, subseções e perguntas (inclusive subcampos de perguntas COMPOSTA). Esses itens recebem `deletedByCascade` com o id do formulário. A cascata é recusada (409) se algum item também for referenciado por outro formulário. As submissões do formulário **não** são excluídas, mas novas submissões para ele são recusadas.

**Restauração.** `POST /{forms|sections|questions|submissions}/{id}/restore`, enquanto `purgeAt` não passou.

- Restaurar um formulário traz de volta só o que a cascata dele excluiu; itens excluídos individualmente antes continuam excluídos.
- Seções e perguntas excluídas pela cascata só voltam pela restauração do formulário.
- Uma seção ou pergunta só pode ser restaurada se o item pai estiver ativo.

**Remoção definitiva.** Submissões excluídas são apagadas pelo MongoDB após `purgeAt` (índice TTL, com atraso de até ~60 s). Formulários, seções e perguntas excluídos **não** são apagados: `purgeAt` só limita a restauração, e submissões antigas continuam podendo consultar a estrutura do formulário.

**Requisito: replica set.** Transações exigem MongoDB em replica set. Os `docker-compose` sobem o Mongo com `--replSet rs0` como replica set de um membro: num volume novo, `scripts/init-replica-set.js` o inicia antes do seed; num volume existente, o healthcheck faz isso na primeira subida (os dados são preservados). Todos os clientes conectam com `directConnection=true`, inclusive fora do Docker: `MONGO_URI=mongodb://localhost:27017/?directConnection=true`.

---

## Desenvolvimento local (hot-reload)

```bash
cd backend/

# Sobe apenas o MongoDB
docker compose -f docker-compose.backend.yml up -d database

# Instala dependências e inicia a API com hot-reload
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```
