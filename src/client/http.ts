/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * How the client asks Agent Ready on Datalayer: one address, the caller's
 * token on every request, JSON both ways, and a refusal thrown with the
 * service's own sentence. No framework, no DOM: it runs in a browser, in
 * Node (an Electron main process, a VS Code extension host) and in a worker.
 */

/** Where Agent Ready answers and who asks. */
export type ReadyClientOptions = {
  /** The origin of the Datalayer service that serves Agent Ready, e.g. `https://example.datalayer.run`. */
  baseUrl: string;
  /** The caller's token. */
  token?: string;
  /** The caller's token, read at each request: for a token that is renewed. Read instead of `token` when given. */
  getToken?: () => string | undefined | Promise<string | undefined>;
  /** The `fetch` to ask with; the platform's own when absent. */
  fetch?: typeof fetch;
};

/** The path every route of Agent Ready is under. */
export const READY_BASE_PATH = '/api/ai-agents/v1/ready';

/** The address of a route of Agent Ready. */
export const readyUrl = (baseUrl: string, path: string): string => `${baseUrl.replace(/\/+$/, '')}${READY_BASE_PATH}${path}`;

/** The sentence an answer that is not a success says: the service's `detail`, else its status. */
export function refusalOf(status: number, body: unknown): string {
  const detail = body && typeof body === 'object' ? (body as { detail?: unknown }).detail : undefined;
  if (typeof detail === 'string' && detail) {
    return detail;
  }
  return `Agent Ready did not answer (${status}). Try again in a moment.`;
}

/** An answer that is not a success: its status, its body as it came, and its sentence as the message. */
export class ReadyRefused extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown) {
    super(refusalOf(status, body));
    this.name = 'ReadyRefused';
    this.status = status;
    this.body = body;
    Object.setPrototypeOf(this, ReadyRefused.prototype);
  }
}

/** A request, answered as the platform's `Response`: the token set, a JSON body written. */
export async function readyFetch(
  client: ReadyClientOptions,
  path: string,
  init: { method?: string; body?: unknown } = {}
): Promise<Response> {
  if (!client.baseUrl) {
    throw new Error('Agent Ready has no address: give the client its baseUrl.');
  }
  const token = client.getToken ? await client.getToken() : client.token;
  const ask = client.fetch ?? globalThis.fetch;
  return ask(readyUrl(client.baseUrl, path), {
    method: init.method ?? 'GET',
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.body === undefined ? {} : { 'Content-Type': 'application/json' })
    },
    ...(init.body === undefined ? {} : { body: JSON.stringify(init.body) })
  });
}

/** A request answered in JSON; a refusal throws {@link ReadyRefused}. */
export async function readyRequest<T = unknown>(
  client: ReadyClientOptions,
  path: string,
  init: { method?: string; body?: unknown } = {}
): Promise<T> {
  const response = await readyFetch(client, path, init);
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ReadyRefused(response.status, body);
  }
  return body as T;
}
