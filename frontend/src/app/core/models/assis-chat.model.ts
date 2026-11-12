/** Contratos do chat do Assis (backend: /api/v1/assis-chat, ver vision-engine/assis_chat.py). */

export type ChatStage = 'naming' | 'collecting' | 'reviewing' | 'finalized';
export type DraftQuestionType = 'ABERTA' | 'ESTIMULADA' | 'MULTIPLA' | 'COMPOSTA';

export interface DraftOption {
  label: string;
  value: string;
}

export interface DraftQuestion {
  id: string;
  title: string;
  type: DraftQuestionType;
  options: DraftOption[];
  inputFormat: 'texto' | 'data' | 'numero' | null;
  required: boolean;
  compositeFields: string[];
  parentItem: string;
}

export interface DraftSection {
  id: string;
  title: string;
  questions: string[];
}

export interface Draft {
  form_name: string | null;
  sections: DraftSection[];
  questions: Record<string, DraftQuestion>;
  ready: boolean;
}

/** Operação proposta pela IA (ou pelo painel) sobre o rascunho. */
export interface DraftOp {
  op: string;
  [key: string]: unknown;
}

export interface OpResult {
  op: string;
  ok: boolean;
  id: string | null;
  detalhe: string;
}

export interface ChatAttachment {
  nome: string;
  tipo: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  criado_em: string;
  anexo?: ChatAttachment;
  /** Lote de perguntas sugeridas a partir de um anexo, aguardando revisão. */
  pendente_id?: string;
}

export interface PendingBatch {
  id: string;
  origem: string;
  ops: DraftOp[];
  criado_em: string;
}

export interface AssisChatSession {
  id_sessao: string;
  stage: ChatStage;
  draft: Draft;
  mensagens: ChatMessage[];
  pendentes: PendingBatch[];
  pode_finalizar: boolean;
  problemas: string[];
  form_id: string | null;
}

export interface AssisChatSessionResult {
  sessao: AssisChatSession;
  resultados: OpResult[];
}

export interface AssisChatFinalizeResult {
  form_id: string;
  sessao: AssisChatSession;
}

/** Eventos SSE de POST /sessions/{id}/mensagens, na ordem em que chegam. */
export type AssisChatEvent =
  | { type: 'user_message'; data: ChatMessage }
  | { type: 'status'; data: { mensagem: string } }
  | { type: 'ops'; data: { resultados: OpResult[]; pendente: PendingBatch | null } }
  | { type: 'draft'; data: { draft: Draft; stage: ChatStage; problemas: string[] } }
  | { type: 'token'; data: { text: string } }
  | { type: 'error'; data: { mensagem: string } }
  | { type: 'done'; data: ChatMessage };
