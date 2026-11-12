import {
  Component,
  DestroyRef,
  ElementRef,
  OnInit,
  computed,
  effect,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Router } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MatTooltipModule } from '@angular/material/tooltip';
import { NgIcon, provideIcons } from '@ng-icons/core';
import {
  lucideArrowLeft,
  lucideBot,
  lucideCheck,
  lucideFileText,
  lucideFileX,
  lucideListChecks,
  lucideLoaderCircle,
  lucidePaperclip,
  lucideRotateCcw,
  lucideSendHorizontal,
  lucideSparkles,
  lucideX,
} from '@ng-icons/lucide';
import { TranslateModule, TranslateService } from '@ngx-translate/core';
import { ToastrService } from 'ngx-toastr';
import { Subscription } from 'rxjs';
import {
  AssisChatEvent,
  AssisChatSession,
  ChatMessage,
  ChatStage,
  Draft,
  DraftOp,
  DraftQuestion,
  PendingBatch,
} from '../../../../core/models/assis-chat.model';
import { isAcceptedVisionFile } from '../../../../core/models/vision.model';
import { AssisChatHttpError, AssisChatService } from '../../../../core/services/assis-chat.service';
import { fadeIn } from '../../../../shared/animations/fade.animation';
import { VoiceInputComponent } from '../../../../shared/components/voice-input/voice-input.component';
import { AssisDraftPanelComponent } from './assis-draft-panel.component';

const SESSION_STORAGE_KEY = 'assis-chat-session';

/**
 * Opção B de /create/assis: o Assis conduz a criação do formulário conversando.
 * O rascunho (memória da sessão) vive no backend; aqui só refletimos o que ele devolve.
 */
@Component({
  selector: 'app-create-assis-chat',
  standalone: true,
  imports: [
    NgTemplateOutlet,
    MatButtonModule,
    MatCheckboxModule,
    MatTooltipModule,
    NgIcon,
    TranslateModule,
    VoiceInputComponent,
    AssisDraftPanelComponent,
  ],
  providers: [
    provideIcons({
      lucideArrowLeft,
      lucideBot,
      lucideCheck,
      lucideFileText,
      lucideFileX,
      lucideListChecks,
      lucideLoaderCircle,
      lucidePaperclip,
          lucideRotateCcw,
      lucideSendHorizontal,
      lucideSparkles,
          lucideX,
    }),
  ],
  templateUrl: './create-assis-chat.component.html',
  styleUrl: './create-assis-chat.component.css',
  animations: [fadeIn],
})
export class CreateAssisChatComponent implements OnInit {
  private readonly chatService = inject(AssisChatService);
  private readonly router = inject(Router);
  private readonly toastr = inject(ToastrService);
  private readonly translate = inject(TranslateService);
  private readonly destroyRef = inject(DestroyRef);

  private readonly messageList = viewChild<ElementRef<HTMLElement>>('messageList');
  private readonly composer = viewChild<ElementRef<HTMLTextAreaElement>>('composer');

  readonly sessionId = signal<string | null>(null);
  readonly messages = signal<ChatMessage[]>([]);
  readonly draft = signal<Draft | null>(null);
  readonly stage = signal<ChatStage>('naming');
  readonly pendentes = signal<PendingBatch[]>([]);
  readonly problemas = signal<string[]>([]);

  readonly loading = signal(true);
  readonly sending = signal(false);
  /** Turno de conversa em andamento (mostra "digitando…" / texto em streaming). */
  readonly turnActive = signal(false);
  readonly finalizing = signal(false);
  readonly streamingText = signal('');
  readonly statusText = signal('');

  readonly composerText = signal('');
  readonly dictationPreview = signal('');
  readonly selectedFile = signal<File | null>(null);
  readonly showDraftPanel = signal(false);
  /** Índices desmarcados por lote pendente (padrão: todos aceitos). */
  readonly pendingUnchecked = signal<Record<string, number[]>>({});

  readonly busy = computed(() => this.sending() || this.finalizing() || this.loading());
  readonly canSend = computed(
    () => !this.busy() && this.stage() !== 'finalized' && (!!this.composerText().trim() || !!this.selectedFile())
  );
  readonly canFinalize = computed(
    () => !this.busy() && this.stage() !== 'finalized' && !!this.draft() && this.problemas().length === 0
  );
  readonly questionCount = computed(() => {
    const draft = this.draft();
    return draft ? Object.values(draft.questions).filter(q => !q.parentItem).length : 0;
  });

  private turnSubscription: Subscription | null = null;

  constructor() {
    // Mantém a conversa rolada até o fim conforme mensagens e tokens chegam
    effect(() => {
      this.messages();
      this.streamingText();
      this.statusText();
      queueMicrotask(() => {
        const el = this.messageList()?.nativeElement;
        if (el) {
          el.scrollTop = el.scrollHeight;
        }
      });
    });
    this.destroyRef.onDestroy(() => this.turnSubscription?.unsubscribe());
  }

  ngOnInit(): void {
    const savedId = this.readSavedSessionId();
    if (savedId) {
      this.chatService.getSession(savedId).subscribe({
        next: session => this.applySession(session),
        error: () => this.startNewSession(),
      });
    } else {
      this.startNewSession();
    }
  }

  // ---------------------------------------------------------------------------
  // Sessão
  // ---------------------------------------------------------------------------
  startNewSession(): void {
    this.loading.set(true);
    this.chatService.createSession().subscribe({
      next: session => this.applySession(session),
      error: () => {
        this.loading.set(false);
        this.toastr.error(this.translate.instant('CREATE_FORM.ASSIS_CHAT.ERRORS.START_FAILED'));
      },
    });
  }

  restart(): void {
    const id = this.sessionId();
    this.turnSubscription?.unsubscribe();
    this.sending.set(false);
    this.turnActive.set(false);
    this.streamingText.set('');
    this.statusText.set('');
    if (id && this.stage() !== 'finalized') {
      this.chatService.discard(id).subscribe({ error: () => undefined });
    }
    this.clearSavedSessionId();
    this.startNewSession();
  }

  private applySession(session: AssisChatSession): void {
    this.sessionId.set(session.id_sessao);
    this.messages.set(session.mensagens);
    this.draft.set(session.draft);
    this.stage.set(session.stage);
    this.pendentes.set(session.pendentes);
    this.problemas.set(session.problemas);
    this.loading.set(false);
    if (session.stage === 'finalized') {
      this.clearSavedSessionId();
    } else {
      this.saveSessionId(session.id_sessao);
    }
  }

  // ---------------------------------------------------------------------------
  // Envio de mensagens (streaming)
  // ---------------------------------------------------------------------------
  send(): void {
    const id = this.sessionId();
    if (!id || !this.canSend()) {
      return;
    }
    const text = this.composerText().trim();
    const file = this.selectedFile();

    const optimisticId = `local-${Date.now()}`;
    this.messages.update(list => [
      ...list,
      {
        id: optimisticId,
        role: 'user',
        content: text,
        criado_em: new Date().toISOString(),
        ...(file ? { anexo: { nome: file.name, tipo: file.type } } : {}),
      },
    ]);
    this.composerText.set('');
    this.selectedFile.set(null);
    this.sending.set(true);
    this.turnActive.set(true);
    this.streamingText.set('');
    this.statusText.set('');

    this.turnSubscription = this.chatService.sendMessage(id, text, file).subscribe({
      next: event => this.handleEvent(event, optimisticId),
      error: error => this.handleTurnError(error, optimisticId, text),
      complete: () => this.finishTurn(),
    });
  }

  private handleEvent(event: AssisChatEvent, optimisticId: string): void {
    switch (event.type) {
      case 'user_message':
        this.messages.update(list => list.map(m => (m.id === optimisticId ? event.data : m)));
        break;
      case 'status':
        this.statusText.set(event.data.mensagem);
        break;
      case 'ops':
        if (event.data.pendente) {
          const pending = event.data.pendente;
          this.pendentes.update(list => [...list, pending]);
        }
        break;
      case 'draft':
        this.draft.set(event.data.draft);
        this.stage.set(event.data.stage);
        this.problemas.set(event.data.problemas);
        break;
      case 'token':
        this.statusText.set('');
        this.streamingText.update(text => text + event.data.text);
        break;
      case 'error':
        this.toastr.error(event.data.mensagem);
        break;
      case 'done':
        this.messages.update(list => [...list, event.data]);
        this.streamingText.set('');
        this.statusText.set('');
        break;
    }
  }

  private handleTurnError(error: unknown, optimisticId: string, text: string): void {
    // Mensagem não chegou ao servidor: devolve o texto ao campo para reenviar
    if (error instanceof AssisChatHttpError) {
      this.messages.update(list => list.filter(m => m.id !== optimisticId));
      this.composerText.set(text);
      const key = error.status === 409 ? 'CREATE_FORM.ASSIS_CHAT.ERRORS.BUSY' : 'CREATE_FORM.ASSIS_CHAT.ERRORS.SEND_FAILED';
      this.toastr.error(error.status === 409 || !error.message ? this.translate.instant(key) : error.message);
    } else {
      this.toastr.error(this.translate.instant('CREATE_FORM.ASSIS_CHAT.ERRORS.CONNECTION'));
      this.reloadSession();
    }
    this.finishTurn();
  }

  private finishTurn(): void {
    // Stream encerrado sem 'done' (queda de conexão): o que foi gerado fica visível
    const partial = this.streamingText();
    if (partial) {
      this.messages.update(list => [
        ...list,
        { id: `partial-${Date.now()}`, role: 'assistant', content: partial, criado_em: new Date().toISOString() },
      ]);
    }
    this.streamingText.set('');
    this.statusText.set('');
    this.sending.set(false);
    this.turnActive.set(false);
    this.turnSubscription = null;
    queueMicrotask(() => this.composer()?.nativeElement.focus());
  }

  private reloadSession(): void {
    const id = this.sessionId();
    if (id) {
      this.chatService.getSession(id).subscribe({ next: s => this.applySession(s), error: () => undefined });
    }
  }

  // ---------------------------------------------------------------------------
  // Composer: texto, voz e anexo
  // ---------------------------------------------------------------------------
  onComposerInput(event: Event): void {
    this.composerText.set((event.target as HTMLTextAreaElement).value);
  }

  onComposerKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      this.send();
    }
  }

  /** Ditado: o texto transcrito entra no campo para o usuário revisar antes de enviar. */
  appendDictation(text: string): void {
    this.composerText.update(current => (current.trim() ? `${current.trimEnd()} ${text}` : text));
    this.dictationPreview.set('');
    queueMicrotask(() => this.composer()?.nativeElement.focus());
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    input.value = '';
    if (!file) {
      return;
    }
    if (!isAcceptedVisionFile(file)) {
      this.toastr.error(this.translate.instant('CREATE_FORM.VISION.ERRORS.INVALID_FILE_TYPE'));
      return;
    }
    this.selectedFile.set(file);
  }

  removeSelectedFile(): void {
    this.selectedFile.set(null);
  }

  /** Atalho: pede ao Assis para revisar o formulário (ele responde com o resumo). */
  askForReview(): void {
    this.composerText.set(this.translate.instant('CREATE_FORM.ASSIS_CHAT.QUICK.REVIEW_TEXT'));
    this.send();
  }

  // ---------------------------------------------------------------------------
  // Sugestões vindas de anexo (humano no circuito)
  // ---------------------------------------------------------------------------
  pendingFor(message: ChatMessage): PendingBatch | null {
    return message.pendente_id ? (this.pendentes().find(p => p.id === message.pendente_id) ?? null) : null;
  }

  /** Lotes pendentes cuja mensagem do Assis ainda está sendo gerada. */
  readonly orphanPendentes = computed(() => {
    const linked = new Set(this.messages().map(m => m.pendente_id).filter(Boolean));
    return this.pendentes().filter(p => !linked.has(p.id));
  });

  isPendingChecked(batch: PendingBatch, index: number): boolean {
    return !(this.pendingUnchecked()[batch.id] ?? []).includes(index);
  }

  togglePending(batch: PendingBatch, index: number, checked: boolean): void {
    this.pendingUnchecked.update(map => {
      const current = new Set(map[batch.id] ?? []);
      if (checked) {
        current.delete(index);
      } else {
        current.add(index);
      }
      return { ...map, [batch.id]: [...current] };
    });
  }

  checkedCount(batch: PendingBatch): number {
    return batch.ops.length - (this.pendingUnchecked()[batch.id] ?? []).length;
  }

  resolvePending(batch: PendingBatch, acao: 'aceitar' | 'descartar'): void {
    const id = this.sessionId();
    if (!id || this.busy()) {
      return;
    }
    const indices = batch.ops.map((_, i) => i).filter(i => this.isPendingChecked(batch, i));
    if (acao === 'aceitar' && !indices.length) {
      return;
    }
    this.sending.set(true);
    this.chatService.resolvePending(id, batch.id, acao, acao === 'aceitar' ? indices : undefined).subscribe({
      next: ({ sessao }) => {
        this.applySession(sessao);
        this.sending.set(false);
      },
      error: (error: HttpErrorResponse) => {
        this.sending.set(false);
        this.toastr.error(this.httpDetail(error) ?? this.translate.instant('CREATE_FORM.ASSIS_CHAT.ERRORS.SEND_FAILED'));
      },
    });
  }

  describeOp(op: DraftOp): string {
    const title = String(op['title'] ?? op['name'] ?? '');
    if (op.op === 'set_form_name') {
      return this.translate.instant('CREATE_FORM.ASSIS_CHAT.PENDING.FORM_NAME', { name: title });
    }
    const options = Array.isArray(op['options']) ? (op['options'] as unknown[]).map(o => this.optionLabel(o)) : [];
    const subFields = Array.isArray(op['sub_fields']) ? (op['sub_fields'] as unknown[]).map(o => this.optionLabel(o)) : [];
    const detail = options.length ? `: ${options.join(' | ')}` : subFields.length ? `: ${subFields.join(', ')}` : '';
    return `${title}${detail}`;
  }

  private optionLabel(value: unknown): string {
    if (value && typeof value === 'object') {
      const obj = value as Record<string, unknown>;
      return String(obj['label'] ?? obj['title'] ?? obj['value'] ?? '');
    }
    return String(value ?? '');
  }

  // ---------------------------------------------------------------------------
  // Painel do rascunho (edição direta)
  // ---------------------------------------------------------------------------
  renameQuestion(question: DraftQuestion, title: string): void {
    this.patchDraft([{ op: 'update_question', id: question.id, title }]);
  }

  removeQuestion(question: DraftQuestion): void {
    this.patchDraft([{ op: 'remove_question', id: question.id }]);
  }

  private patchDraft(ops: DraftOp[]): void {
    const id = this.sessionId();
    if (!id || this.busy()) {
      return;
    }
    this.sending.set(true);
    this.chatService.patchDraft(id, ops).subscribe({
      next: ({ sessao, resultados }) => {
        this.applySession(sessao);
        this.sending.set(false);
        const rejected = resultados.find(r => !r.ok);
        if (rejected) {
          this.toastr.warning(rejected.detalhe);
        }
      },
      error: (error: HttpErrorResponse) => {
        this.sending.set(false);
        this.toastr.error(this.httpDetail(error) ?? this.translate.instant('CREATE_FORM.ASSIS_CHAT.ERRORS.SEND_FAILED'));
      },
    });
  }

  // ---------------------------------------------------------------------------
  // Finalização
  // ---------------------------------------------------------------------------
  finalize(): void {
    const id = this.sessionId();
    if (!id || !this.canFinalize()) {
      return;
    }
    this.finalizing.set(true);
    this.chatService.finalize(id).subscribe({
      next: ({ form_id, sessao }) => {
        this.applySession(sessao);
        this.finalizing.set(false);
        this.toastr.success(this.translate.instant('CREATE_FORM.ASSIS_CHAT.SUCCESS.CREATED'));
        this.router.navigate(['/forms', form_id]);
      },
      error: (error: HttpErrorResponse) => {
        this.finalizing.set(false);
        const problems = error.error?.detail?.problemas as string[] | undefined;
        if (problems?.length) {
          this.problemas.set(problems);
        }
        this.toastr.error(problems?.join('; ') ?? this.translate.instant('CREATE_FORM.ASSIS_CHAT.ERRORS.FINALIZE_FAILED'));
      },
    });
  }

  toggleDraftPanel(): void {
    this.showDraftPanel.update(v => !v);
  }

  goBack(): void {
    this.router.navigate(['/create/assis']);
  }

  // ---------------------------------------------------------------------------
  // Utilitários
  // ---------------------------------------------------------------------------
  private httpDetail(error: HttpErrorResponse): string | null {
    const detail = error.error?.detail;
    return typeof detail === 'string' ? detail : null;
  }

  private readSavedSessionId(): string | null {
    try {
      return sessionStorage.getItem(SESSION_STORAGE_KEY);
    } catch {
      return null;
    }
  }

  private saveSessionId(id: string): void {
    try {
      sessionStorage.setItem(SESSION_STORAGE_KEY, id);
    } catch {
      // armazenamento indisponível: a conversa só não será retomada ao recarregar
    }
  }

  private clearSavedSessionId(): void {
    try {
      sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } catch {
      // idem
    }
  }
}
