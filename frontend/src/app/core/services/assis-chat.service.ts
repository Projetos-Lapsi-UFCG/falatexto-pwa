import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { API_BASE_URL, VISION_API_TOKEN } from '../config/api.config';
import {
  AssisChatEvent,
  AssisChatFinalizeResult,
  AssisChatSession,
  AssisChatSessionResult,
  DraftOp,
} from '../models/assis-chat.model';

const BASE_URL = `${API_BASE_URL}/assis-chat/sessions`;
const AUTH_HEADERS = { Authorization: `Bearer ${VISION_API_TOKEN}` };

/** Erro HTTP do envio de mensagem (o fetch não passa pelo HttpClient). */
export class AssisChatHttpError extends Error {
  constructor(
    readonly status: number,
    message: string
  ) {
    super(message);
  }
}

/**
 * Parser incremental de Server-Sent Events. Recebe pedaços de texto em qualquer
 * fronteira e devolve os eventos completos; o resto fica em `buffer`.
 */
export function parseSseChunk(buffer: string, chunk: string): { events: AssisChatEvent[]; buffer: string } {
  const text = (buffer + chunk).replace(/\r\n/g, '\n');
  const blocks = text.split('\n\n');
  const rest = blocks.pop() ?? '';
  const events: AssisChatEvent[] = [];

  for (const block of blocks) {
    let type = 'message';
    const dataLines: string[] = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) {
        type = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).replace(/^ /, ''));
      }
    }
    if (!dataLines.length) {
      continue;
    }
    try {
      events.push({ type, data: JSON.parse(dataLines.join('\n')) } as AssisChatEvent);
    } catch {
      // bloco corrompido: ignora sem derrubar o stream
    }
  }
  return { events, buffer: rest };
}

/** Comunicação com o chat do Assis (/assis-chat, proxy para o Vision Engine). */
@Injectable({ providedIn: 'root' })
export class AssisChatService {
  private readonly http = inject(HttpClient);

  createSession(): Observable<AssisChatSession> {
    return this.http.post<AssisChatSession>(BASE_URL, null, { headers: AUTH_HEADERS });
  }

  getSession(id: string): Observable<AssisChatSession> {
    return this.http.get<AssisChatSession>(`${BASE_URL}/${id}`, { headers: AUTH_HEADERS });
  }

  discard(id: string): Observable<unknown> {
    return this.http.delete(`${BASE_URL}/${id}`, { headers: AUTH_HEADERS });
  }

  resolvePending(id: string, pendingId: string, acao: 'aceitar' | 'descartar', indices?: number[]): Observable<AssisChatSessionResult> {
    return this.http.post<AssisChatSessionResult>(
      `${BASE_URL}/${id}/pendentes/${pendingId}`,
      { acao, indices: indices ?? null },
      { headers: AUTH_HEADERS }
    );
  }

  patchDraft(id: string, ops: DraftOp[]): Observable<AssisChatSessionResult> {
    return this.http.patch<AssisChatSessionResult>(`${BASE_URL}/${id}/draft`, { ops }, { headers: AUTH_HEADERS });
  }

  finalize(id: string): Observable<AssisChatFinalizeResult> {
    return this.http.post<AssisChatFinalizeResult>(`${BASE_URL}/${id}/finalizar`, null, { headers: AUTH_HEADERS });
  }

  /**
   * Envia texto e/ou anexo e emite os eventos SSE do turno conforme chegam.
   * Usa fetch porque o HttpClient não expõe o corpo de um POST em streaming.
   * Cancelar a inscrição aborta a requisição.
   */
  sendMessage(id: string, texto: string, file: File | null): Observable<AssisChatEvent> {
    return new Observable<AssisChatEvent>(subscriber => {
      const controller = new AbortController();
      const body = new FormData();
      body.append('texto', texto);
      if (file) {
        body.append('arquivo', file);
      }

      (async () => {
        const response = await fetch(`${BASE_URL}/${id}/mensagens`, {
          method: 'POST',
          body,
          headers: { ...AUTH_HEADERS, Accept: 'text/event-stream' },
          signal: controller.signal,
        });
        if (!response.ok || !response.body) {
          let detail = response.statusText;
          try {
            const json = await response.json();
            detail = typeof json?.detail === 'string' ? json.detail : detail;
          } catch {
            // corpo não-JSON
          }
          throw new AssisChatHttpError(response.status, detail);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) {
            break;
          }
          const parsed = parseSseChunk(buffer, decoder.decode(value, { stream: true }));
          buffer = parsed.buffer;
          parsed.events.forEach(event => subscriber.next(event));
        }
        parseSseChunk(buffer, decoder.decode() + '\n\n').events.forEach(event => subscriber.next(event));
        subscriber.complete();
      })().catch(error => {
        if (!controller.signal.aborted) {
          subscriber.error(error);
        }
      });

      return () => controller.abort();
    });
  }
}
