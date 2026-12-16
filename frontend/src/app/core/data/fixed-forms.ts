import { FieldOption, Form, QuestionField, Section } from '../models/form.model';

/**
 * Formulários fixos do app.
 *
 * Ficam definidos aqui no frontend e nunca são gravados no banco: aparecem
 * para qualquer usuário, não podem ser excluídos (nem pelo app, nem pela API,
 * já que não existem lá) e só podem ser preenchidos. As submissões deles vão
 * para o backend normalmente, com o `formId` abaixo — o POST /submissions só
 * recusa formId de formulário existente *e* excluído, então aceita estes.
 *
 * Os ids usam o prefixo `form_fixo_`, que nunca colide com o padrão
 * `form_NNN` dos formulários criados pelo app (ver FormApiService).
 *
 * Para mudar o conteúdo de um formulário fixo, edite este arquivo. Atenção:
 * mudar o `id` de uma pergunta/opção faz as submissões antigas perderem o
 * rótulo dela (passam a aparecer com o id humanizado).
 */

const SIM_NAO_NA: Array<[string, string]> = [
  ['sim', 'Sim'],
  ['nao', 'Não'],
  ['na', 'Não se aplica'],
];

/** Opções de escolha única (prefixadas pelo id da pergunta). */
function choices(questionId: string, labels: Array<[string, string]>): FieldOption[] {
  return labels.map(([suffix, label]) => ({ id: `${questionId}_${suffix}`, label }));
}

/** Campo de texto que acompanha uma escolha única (radio_with_fields). */
function field(id: string, label: string, complementType: 'text' | 'number' = 'text'): FieldOption {
  return { id, label, hasComplement: true, complementLabel: label, complementType };
}

/** "Contagem de ...": Sim / Não / Não se aplica + quantidades entregues e conferidas. */
function contagem(id: string, label: string, conferidasLabel: string): QuestionField {
  return {
    id,
    label,
    type: 'radio_with_fields',
    options: [
      ...choices(id, SIM_NAO_NA),
      field(`${id}_entregues`, 'Entregues', 'number'),
      field(`${id}_conferidas`, conferidasLabel, 'number'),
    ],
  };
}

const ANTES_DA_INDUCAO: Section = {
  id: 'csg_inducao',
  name: 'Antes da indução anestésica',
  questions: [
    {
      id: 'csg_paciente_confirmou',
      label: 'Paciente confirmou',
      type: 'text_group',
      options: [
        { id: 'csg_paciente_confirmou_identidade', label: 'Identidade' },
        { id: 'csg_paciente_confirmou_sitio', label: 'Sítio cirúrgico correto' },
        { id: 'csg_paciente_confirmou_procedimento', label: 'Procedimento' },
        { id: 'csg_paciente_confirmou_consentimento', label: 'Consentimento' },
      ],
    },
    {
      id: 'csg_sitio_demarcado',
      label: 'Sítio demarcado (Lateralidade)',
      type: 'radio_group',
      options: choices('csg_sitio_demarcado', SIM_NAO_NA),
    },
    {
      id: 'csg_seguranca_anestesica',
      label: 'Verificação da segurança anestésica',
      type: 'checkbox_group',
      options: [
        { id: 'csg_seguranca_anestesica_montagem_so', label: 'Montagem da SO de acordo com o procedimento' },
        { id: 'csg_seguranca_anestesica_material', label: 'Material anestésico disponível, revisados e funcionantes' },
        { id: 'csg_seguranca_anestesica_outro', label: 'Outro', freeText: true },
      ],
    },
    {
      id: 'csg_via_aerea',
      label: 'Via aérea difícil/broncoaspiração',
      type: 'radio_group',
      options: choices('csg_via_aerea', [
        ['nao', 'Não'],
        ['sim_equipamento', 'Sim e equipamento/assistência disponíveis'],
      ]),
    },
    {
      id: 'csg_perda_sanguinea',
      label: 'Risco de grande perda sanguínea superior a 500 ml ou mais 7 ml/kg em crianças',
      type: 'radio_group',
      options: choices('csg_perda_sanguinea', [
        ['sim', 'Sim'],
        ['nao', 'Não'],
        ['reserva', 'Reserva de sangue disponível'],
      ]),
    },
    {
      id: 'csg_acesso_venoso',
      label: 'Acesso venoso adequado e pérvio',
      type: 'radio_group',
      options: choices('csg_acesso_venoso', [
        ['sim', 'Sim'],
        ['nao', 'Não'],
        ['providenciado', 'Providenciado na SO'],
      ]),
    },
    {
      id: 'csg_reacao_alergica',
      label: 'Histórico de reação alérgica',
      type: 'radio_with_fields',
      options: [
        ...choices('csg_reacao_alergica', [
          ['nao', 'Não'],
          ['sim', 'Sim'],
        ]),
        field('csg_reacao_alergica_qual', 'Qual?'),
      ],
    },
  ],
};

const ANTES_DA_INCISAO: Section = {
  id: 'csg_incisao',
  name: 'Antes da incisão anestésica',
  questions: [
    {
      id: 'csg_apresentacao_equipe',
      label: 'Apresentação oral de cada membro da equipe pelo nome e função',
      type: 'boolean',
    },
    {
      id: 'csg_confirmacao_verbal',
      label:
        'Cirurgião, o anestesista e equipe de enfermagem confirmam verbalmente: nome do paciente, sítio cirúrgico e procedimento a ser realizado',
      type: 'boolean',
    },
    {
      id: 'csg_antibiotico',
      label: 'Antibiótico profilático',
      type: 'boolean_na',
    },
    {
      id: 'csg_revisao_cirurgiao',
      label: 'Revisão do cirurgião. Momentos críticos do procedimento, tempos principais, riscos, perda sanguínea',
      type: 'boolean',
    },
    {
      id: 'csg_revisao_anestesista',
      label: 'Revisão do anestesista. Há alguma preocupação em relação ao paciente?',
      type: 'boolean',
    },
    {
      id: 'csg_revisao_enfermagem',
      label: 'Revisão de enfermagem',
      type: 'divider',
    },
    {
      id: 'csg_esterilizacao',
      label: 'Correta esterilização do material cirúrgico com fixação dos integradores ao prontuário',
      type: 'boolean',
    },
    {
      id: 'csg_placa_eletrocauterio',
      label: 'Placa de eletrocautério posicionada',
      type: 'boolean',
    },
    {
      id: 'csg_equipamentos',
      label: 'Equipamentos disponíveis e funcionantes',
      type: 'boolean',
    },
    {
      id: 'csg_insumos',
      label: 'Insumos e instrumentais disponíveis',
      type: 'boolean',
    },
  ],
};

const ANTES_DA_SAIDA: Section = {
  id: 'csg_saida',
  name: 'Antes da saída do paciente da sala de cirurgia',
  questions: [
    {
      id: 'csg_confirmacao_procedimento',
      label: 'Confirmação do procedimento realizado',
      type: 'boolean',
    },
    contagem('csg_contagem_compressas', 'Contagem de compressas', 'Conferidas'),
    contagem('csg_contagem_instrumentos', 'Contagem de instrumentos', 'Conferidos'),
    contagem('csg_contagem_agulhas', 'Contagem de agulhas', 'Conferidas'),
    {
      id: 'csg_amostra_cirurgica',
      label: 'Amostra cirúrgica identificada adequadamente',
      type: 'radio_with_fields',
      options: [
        ...choices('csg_amostra_cirurgica', SIM_NAO_NA),
        field('csg_amostra_cirurgica_requisicao', 'Requisição completa'),
      ],
    },
    {
      id: 'csg_problema_equipamentos',
      label: 'Problema com equipamentos que deve ser solucionado',
      type: 'radio_with_fields',
      options: [
        ...choices('csg_problema_equipamentos', SIM_NAO_NA),
        field('csg_problema_equipamentos_comunicado', 'Comunicado à enfermeira para providenciar a solução'),
      ],
    },
    {
      id: 'csg_recomendacoes',
      label: 'Recomendações importantes na recuperação pós-anestésica e pós-operatória do paciente',
      type: 'text_group',
      options: [
        { id: 'csg_recomendacoes_cirurgiao', label: 'Cirurgião' },
        { id: 'csg_recomendacoes_anestesista', label: 'Anestesista' },
        { id: 'csg_recomendacoes_enfermagem', label: 'Enfermagem' },
      ],
    },
  ],
};

function countQuestions(sections: Section[]): number {
  return sections.reduce(
    (total, section) => total + section.questions.filter(q => q.type !== 'divider').length,
    0
  );
}

const CIRURGIA_SEGURA_SECTIONS = [ANTES_DA_INDUCAO, ANTES_DA_INCISAO, ANTES_DA_SAIDA];

export const CIRURGIA_SEGURA_FORM: Form = {
  id: 'form_fixo_cirurgia_segura',
  name: 'Lista de verificação da cirurgia segura',
  questions: countQuestions(CIRURGIA_SEGURA_SECTIONS),
  entity: '',
  createdAt: '2026-12-09T12:00:00.000Z',
  fixed: true,
  collectsPatientData: true,
  sections: CIRURGIA_SEGURA_SECTIONS,
};

/** Todos os formulários fixos, na ordem em que aparecem no topo do dashboard. */
export const FIXED_FORMS: readonly Form[] = [CIRURGIA_SEGURA_FORM];

export function getFixedForm(id: string): Form | undefined {
  return FIXED_FORMS.find(form => form.id === id);
}

export function isFixedFormId(id: string): boolean {
  return getFixedForm(id) !== undefined;
}
