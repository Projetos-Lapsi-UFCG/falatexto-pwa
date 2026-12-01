import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { AssisChatEvent } from '../models/assis-chat.model';
import { API_BASE_URL } from '../config/api.config';
import { AssisChatHttpError, AssisChatService, parseSseChunk } from './assis-chat.service';

describe('parseSseChunk', () => {
  it('parses complete events and keeps the incomplete tail in the buffer', () => {
    const first = parseSseChunk('', 'event: token\ndata: {"text":"Olá"}\n\nevent: tok');
    expect(first.events).toEqual([{ type: 'token', data: { text: 'Olá' } }]);
    expect(first.buffer).toBe('event: tok');

    const second = parseSseChunk(first.buffer, 'en\ndata: {"text":"!"}\n\n');
    expect(second.events).toEqual([{ type: 'token', data: { text: '!' } }]);
    expect(second.buffer).toBe('');
  });

  it('handles CRLF line endings and skips malformed JSON', () => {
    const { events } = parseSseChunk('', 'event: status\r\ndata: {"mensagem":"ok"}\r\n\r\nevent: token\ndata: {quebrado\n\n');
    expect(events).toEqual([{ type: 'status', data: { mensagem: 'ok' } }]);
  });
});

describe('AssisChatService', () => {
  let service: AssisChatService;
  let httpMock: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    service = TestBed.inject(AssisChatService);
    httpMock = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    httpMock.verify();
    vi.unstubAllGlobals();
  });

  it('createSession() posts with the bearer token', () => {
    service.createSession().subscribe();
    const req = httpMock.expectOne(`${API_BASE_URL}/assis-chat/sessions`);
    expect(req.request.method).toBe('POST');
    expect(req.request.headers.get('Authorization')).toMatch(/^Bearer /);
    req.flush({});
  });

  it('resolvePending() sends the action and selected indices', () => {
    service.resolvePending('s1', 'p1', 'aceitar', [0, 2]).subscribe();
    const req = httpMock.expectOne(`${API_BASE_URL}/assis-chat/sessions/s1/pendentes/p1`);
    expect(req.request.body).toEqual({ acao: 'aceitar', indices: [0, 2] });
    req.flush({});
  });

  it('sendMessage() streams SSE events split across chunks', async () => {
    const encoder = new TextEncoder();
    const chunks = ['event: token\ndata: {"te', 'xt":"Oi"}\n\nevent: done\ndata: {"id":"m1"}\n\n'];
    const body = new ReadableStream({
      start(controller) {
        chunks.forEach(c => controller.enqueue(encoder.encode(c)));
        controller.close();
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const events = await new Promise<AssisChatEvent[]>((resolve, reject) => {
      const received: AssisChatEvent[] = [];
      service.sendMessage('s1', 'olá', null).subscribe({
        next: e => received.push(e),
        error: reject,
        complete: () => resolve(received),
      });
    });

    expect(events.map(e => e.type)).toEqual(['token', 'done']);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_BASE_URL}/assis-chat/sessions/s1/mensagens`);
    expect((init.body as FormData).get('texto')).toBe('olá');
  });

  it('sendMessage() errors with the backend detail on non-2xx', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'ocupado' }), { status: 409 }))
    );
    const error = await new Promise<unknown>(resolve =>
      service.sendMessage('s1', 'x', null).subscribe({ error: resolve })
    );
    expect(error).toBeInstanceOf(AssisChatHttpError);
    expect((error as AssisChatHttpError).status).toBe(409);
    expect((error as AssisChatHttpError).message).toBe('ocupado');
  });
});
