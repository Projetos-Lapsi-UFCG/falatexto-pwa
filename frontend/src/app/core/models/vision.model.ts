export interface VisionProcessarClinicaResponse {
  mensagem: string;
  id_sessao: string;
  status: string;
  link_consulta: string;
}

/** Tipos de arquivo aceitos pela IA (imagem ou PDF), usados no upload e no chat do Assis. */
export const ACCEPTED_VISION_FILE_TYPES = ['application/pdf', 'image/'];

export function isAcceptedVisionFile(file: File): boolean {
  return ACCEPTED_VISION_FILE_TYPES.some(type => file.type.startsWith(type));
}

export interface VisionPreencherFormularioRequest {
  transcricao: string;
  formulario_nome: string;
  secoes: unknown[];
  respostas_atuais: Record<string, string>;
  checkbox_atuais: Record<string, boolean>;
  etapa_atual: number;
  data_atual?: string;
}

export interface VisionPreencherFormularioResponse {
  answers: Record<string, string>;
  checkboxAnswers: Record<string, boolean>;
  closingData: {
    date?: string;
    responsible?: string;
  };
}
