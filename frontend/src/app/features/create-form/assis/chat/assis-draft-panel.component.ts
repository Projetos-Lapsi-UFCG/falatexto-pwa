import { Component, input, output, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { NgIcon, provideIcons } from '@ng-icons/core';
import { lucidePencil, lucideSparkles, lucideTrash2, lucideX } from '@ng-icons/lucide';
import { TranslateModule } from '@ngx-translate/core';
import { Draft, DraftQuestion, DraftSection } from '../../../../core/models/assis-chat.model';

/** Pré-visualização ao vivo do rascunho do chat do Assis, com edição direta
 *  (renomear/remover). Quem usa aplica as mudanças no backend. */
@Component({
  selector: 'app-assis-draft-panel',
  standalone: true,
  imports: [MatButtonModule, NgIcon, TranslateModule],
  providers: [provideIcons({ lucidePencil, lucideSparkles, lucideTrash2, lucideX })],
  templateUrl: './assis-draft-panel.component.html',
  styleUrl: './assis-draft-panel.component.css',
  host: {
    role: 'complementary',
    '[class.open]': 'open()',
  },
})
export class AssisDraftPanelComponent {
  readonly draft = input<Draft | null>(null);
  readonly problemas = input<string[]>([]);
  readonly busy = input(false);
  /** Folha inferior aberta (só tem efeito em telas estreitas). */
  readonly open = input(false);

  readonly renamed = output<{ question: DraftQuestion; title: string }>();
  readonly removed = output<DraftQuestion>();
  readonly closed = output<void>();

  readonly editingQuestionId = signal<string | null>(null);

  topLevelQuestions(section: DraftSection): DraftQuestion[] {
    const draft = this.draft();
    if (!draft) {
      return [];
    }
    return section.questions.map(id => draft.questions[id]).filter(q => q && !q.parentItem);
  }

  children(question: DraftQuestion): DraftQuestion[] {
    const draft = this.draft();
    return draft ? question.compositeFields.map(id => draft.questions[id]).filter(Boolean) : [];
  }

  typeLabelKey(question: DraftQuestion): string {
    if (question.type === 'ABERTA') {
      return `CREATE_FORM.ASSIS_CHAT.TYPES.${(question.inputFormat ?? 'texto').toUpperCase()}`;
    }
    return `CREATE_FORM.ASSIS_CHAT.TYPES.${question.type}`;
  }

  startEditing(question: DraftQuestion): void {
    this.editingQuestionId.set(question.id);
  }

  cancelEditing(): void {
    this.editingQuestionId.set(null);
  }

  saveTitle(question: DraftQuestion, value: string): void {
    // blur dispara depois de Enter/Esc: só salva se ainda estiver editando
    if (this.editingQuestionId() !== question.id) {
      return;
    }
    this.editingQuestionId.set(null);
    const title = value.trim();
    if (title && title !== question.title) {
      this.renamed.emit({ question, title });
    }
  }
}
