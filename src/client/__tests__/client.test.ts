/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { describe, expect, it } from 'vitest';
import {
  addSite,
  auditStamp,
  bundleOf,
  cellOf,
  chosenSite,
  compareSites,
  downloadFile,
  listAudits,
  listEvaluations,
  listFiles,
  listFixes,
  listJourneys,
  listRuns,
  listSites,
  measuring,
  ownSites,
  readAudit,
  readEvaluation,
  readHistory,
  readJourneyOptions,
  readRun,
  readUsage,
  ReadyRefused,
  readyUrl,
  refusalOf,
  removeEvaluation,
  removeRun,
  removeSite,
  runJourney,
  scoreChange,
  serverFixes,
  setSiteTarget,
  startAudit,
  startRun,
  uploadEvaluation,
  type EvaluationTable,
  type ReadyFix,
  type ReadySite
} from '../index';

type Asked = { url: string; method: string; headers: Record<string, string>; body: unknown };

/** A `fetch` that answers what it is told and keeps what it was asked. */
function fake(answer: unknown, status = 200, headers: Record<string, string> = {}) {
  const asked: Asked[] = [];
  const fetch = (async (url: string, init: RequestInit = {}) => {
    asked.push({
      url,
      method: init.method ?? 'GET',
      headers: init.headers as Record<string, string>,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body
    });
    return new Response(typeof answer === 'string' ? answer : JSON.stringify(answer), { status, headers });
  }) as unknown as typeof globalThis.fetch;
  return { asked, client: { baseUrl: 'https://agents.example/', token: 't0', fetch } };
}

const site = (over: Partial<ReadySite> = {}): ReadySite => ({
  uid: 's1',
  url: 'https://example.com',
  domain: 'example.com',
  role: 'own',
  target: null,
  createdAt: '2026-12-01T00:00:00Z',
  auditStartedAt: null,
  latest: null,
  ...over
});

describe('the address and the token', () => {
  it('asks under /api/ai-agents/v1/ready, whatever slashes the base ends with', () => {
    expect(readyUrl('https://agents.example//', '/sites')).toBe('https://agents.example/api/ai-agents/v1/ready/sites');
  });

  it('sends the token as a bearer, and no content type without a body', async () => {
    const { asked, client } = fake({ sites: [] });
    await listSites(client);
    expect(asked[0]).toEqual({
      url: 'https://agents.example/api/ai-agents/v1/ready/sites',
      method: 'GET',
      headers: { Authorization: 'Bearer t0' },
      body: undefined
    });
  });

  it('reads a renewed token at each request, before the fixed one', async () => {
    const { asked, client } = fake({ sites: [] });
    let turn = 0;
    const renewed = { ...client, getToken: async () => `t${++turn}` };
    await listSites(renewed);
    await listSites(renewed);
    expect(asked.map(one => one.headers.Authorization)).toEqual(['Bearer t1', 'Bearer t2']);
  });

  it('sends no Authorization without a token', async () => {
    const { asked, client } = fake({ sites: [] });
    await listSites({ baseUrl: client.baseUrl, fetch: client.fetch });
    expect(asked[0]?.headers).toEqual({});
  });

  it('refuses to ask without an address', async () => {
    await expect(listSites({ baseUrl: '', token: 't' })).rejects.toThrow('Agent Ready has no address');
  });
});

describe('refusals', () => {
  it('says the service’s own sentence, else the status', () => {
    expect(refusalOf(422, { detail: 'Give a public https address.' })).toBe('Give a public https address.');
    expect(refusalOf(502, null)).toBe('Agent Ready did not answer (502). Try again in a moment.');
    expect(refusalOf(422, { detail: [{ msg: 'x' }] })).toBe('Agent Ready did not answer (422). Try again in a moment.');
  });

  it('throws ReadyRefused with the status and the body', async () => {
    const { client } = fake({ detail: 'That site is not yours.' }, 404);
    const refused = await readAudit(client, 'a1').catch(error => error);
    expect(refused).toBeInstanceOf(ReadyRefused);
    expect(refused.message).toBe('That site is not yours.');
    expect(refused.status).toBe(404);
    expect(refused.body).toEqual({ detail: 'That site is not yours.' });
  });

  it('refuses an answer that is not JSON by its status', async () => {
    const { client } = fake('<html>Bad gateway</html>', 502);
    await expect(listSites(client)).rejects.toThrow('Agent Ready did not answer (502)');
  });

  it('refuses a success without what was asked, rather than reading nothing', async () => {
    await expect(listSites(fake({}).client)).rejects.toThrow('Agent Ready answered without its sites.');
    await expect(readAudit(fake({ audit: null }).client, 'a1')).rejects.toThrow('Agent Ready answered without its audit.');
    await expect(listFixes(fake({ audit: null }).client, 's1')).rejects.toThrow('without its fixes');
  });
});

describe('sites', () => {
  it('lists them', async () => {
    const { client } = fake({ sites: [site()] });
    expect(await listSites(client)).toEqual([site()]);
  });

  it('adds one as the caller’s own by default, a peer or a target when said', async () => {
    const { asked, client } = fake({ site: site() }, 201);
    expect(await addSite(client, 'example.com')).toEqual(site());
    await addSite(client, 'other.example', { role: 'peer', target: 90 });
    expect(asked[0]).toMatchObject({ method: 'POST', url: 'https://agents.example/api/ai-agents/v1/ready/sites', body: { url: 'example.com', role: 'own' } });
    expect(asked[0]?.headers).toEqual({ Authorization: 'Bearer t0', 'Content-Type': 'application/json' });
    expect(asked[1]?.body).toEqual({ url: 'other.example', role: 'peer', target: 90 });
  });

  it('sets and clears a target, and removes a site', async () => {
    const { asked, client } = fake({ site: site({ target: 85 }), removed: 's 1' });
    expect((await setSiteTarget(client, 's 1', 85)).target).toBe(85);
    await setSiteTarget(client, 's 1', null);
    await removeSite(client, 's 1');
    expect(asked.map(one => [one.method, one.url.split('/ready')[1], one.body])).toEqual([
      ['PATCH', '/sites/s%201', { target: 85 }],
      ['PATCH', '/sites/s%201', { target: null }],
      ['DELETE', '/sites/s%201', undefined]
    ]);
  });
});

describe('audits', () => {
  it('starts one, answered running', async () => {
    const { asked, client } = fake({ audit: { uid: 'a1', state: 'running' } }, 202);
    expect((await startAudit(client, 's1')).state).toBe('running');
    expect(asked[0]).toMatchObject({ method: 'POST', url: 'https://agents.example/api/ai-agents/v1/ready/sites/s1/audits', body: undefined });
  });

  it('lists all of them, or one site’s', async () => {
    const { asked, client } = fake({ audits: [] });
    await listAudits(client);
    await listAudits(client, 's/1');
    expect(asked.map(one => one.url.split('/ready')[1])).toEqual(['/audits', '/audits?site=s%2F1']);
  });

  it('reads one in full, the fixes, the history and the comparison', async () => {
    const audit = { uid: 'a1', report: null, layers: [], fixes: [] };
    expect(await readAudit(fake({ audit }).client, 'a1')).toEqual(audit);
    expect(await listFixes(fake({ fixes: [], audit: null }).client, 's1')).toEqual({ fixes: [], audit: null });
    const history = fake({ site: site(), points: [], weekly: true, nextAt: '2026-12-21T00:00:00Z' });
    expect(await readHistory(history.client, 's1')).toEqual({ site: site(), points: [], weekly: true, nextAt: '2026-12-21T00:00:00Z' });
    expect(history.asked[0]?.url).toMatch(/\/ready\/sites\/s1\/history$/);
    const compared = fake({ sites: [{ site: site(), audit: null, layers: [] }] });
    expect(await compareSites(compared.client)).toHaveLength(1);
    expect(compared.asked[0]?.url).toMatch(/\/ready\/compare$/);
  });
});

describe('files', () => {
  it('lists the drafts, with why none could be', async () => {
    const { client } = fake({ files: [], audit: null, error: 'The site did not answer.' });
    expect(await listFiles(client, 's1')).toEqual({ files: [], audit: null, error: 'The site did not answer.' });
  });

  it('downloads one by its path, named by its last part', async () => {
    const { asked, client } = fake('# Example', 200, { 'content-type': 'text/markdown' });
    const file = await downloadFile(client, 's1', '.well-known/llms.txt');
    expect(asked[0]?.url).toBe('https://agents.example/api/ai-agents/v1/ready/sites/s1/files/download?path=.well-known%2Fllms.txt');
    expect(asked[0]?.headers).toEqual({ Authorization: 'Bearer t0' });
    expect(file.name).toBe('llms.txt');
    expect(file.mediaType).toBe('text/markdown');
    expect(await file.blob.text()).toBe('# Example');
  });

  it('says why a download is refused', async () => {
    const { client } = fake({ detail: 'That file is not drafted.' }, 404);
    await expect(downloadFile(client, 's1', 'llms.txt')).rejects.toThrow('That file is not drafted.');
  });
});

describe('journeys', () => {
  it('reads the options, runs one and lists them', async () => {
    const options = { agents: ['ChatGPT-User'], intents: [{ key: 'pricing', question: 'What does it cost?' }] };
    expect(await readJourneyOptions(fake(options).client)).toEqual(options);
    const { asked, client } = fake({ journey: { uid: 'j1', state: 'running' }, journeys: [] }, 201);
    await runJourney(client, 's1', { agent: 'ChatGPT-User', intent: 'pricing' });
    await runJourney(client, 's1', { agent: 'ChatGPT-User' });
    await listJourneys(client, 's1');
    expect(asked.map(one => [one.method, one.url.split('/ready')[1], one.body])).toEqual([
      ['POST', '/sites/s1/journeys', { agent: 'ChatGPT-User', intent: 'pricing' }],
      ['POST', '/sites/s1/journeys', { agent: 'ChatGPT-User' }],
      ['GET', '/journeys?site=s1', undefined]
    ]);
  });
});

describe('evaluations', () => {
  it('uploads a bundle as it is, lists, reads and removes', async () => {
    const bundle = { format: 'agent-ready-results', results: [] };
    const { asked, client } = fake({ evaluation: { uid: 'e1', matrix: [] }, evaluations: [], removed: 'e1' }, 201);
    expect((await uploadEvaluation(client, 's1', bundle)).uid).toBe('e1');
    await listEvaluations(client, 's1');
    await readEvaluation(client, 'e1');
    await removeEvaluation(client, 'e1');
    expect(asked.map(one => [one.method, one.url.split('/ready')[1], one.body])).toEqual([
      ['POST', '/sites/s1/evaluations', bundle],
      ['GET', '/sites/s1/evaluations', undefined],
      ['GET', '/evaluations/e1', undefined],
      ['DELETE', '/evaluations/e1', undefined]
    ]);
  });

  it('reads a chosen file as a bundle, or says why it is not one', () => {
    expect(bundleOf('{"format":"agent-ready-results","results":[]}', 40)).toEqual({ bundle: { format: 'agent-ready-results', results: [] } });
    expect(bundleOf('nope', 4)).toEqual({ refused: 'The file is not JSON: upload the file agent-ready run bundle writes.' });
    expect(bundleOf('{"format":"other"}', 18)).toEqual({ refused: 'The file is not a bundle of results: upload the file agent-ready run bundle writes.' });
    expect(bundleOf('{}', 257 * 1024)).toEqual({ refused: 'The file is larger than 256 KB: bundle fewer results.' });
  });

  it('finds the cell of a goal, level and agent', () => {
    const table: EvaluationTable = {
      id: 'r1',
      kind: 'set',
      createdAt: '',
      goals: ['g'],
      agents: ['agent-a'],
      levels: ['need'],
      repeat: 3,
      cells: [{ goal: 0, level: 'need', agent: 'agent-a', satisfied: 2, graded: 3, again: 0 }]
    };
    expect(cellOf(table, 0, 'need', 'agent-a')?.satisfied).toBe(2);
    expect(cellOf(table, 1, 'need', 'agent-a')).toBeUndefined();
  });
});

describe('runs by a model', () => {
  const hosted = {
    proven: true,
    host: 'example.com',
    hosts: ['example.com', 'www.example.com'],
    says: '',
    model: 'm',
    limits: { perDay: 10, turns: 8, pages: 10, seconds: 120, tokens: 60000, goalChars: 300 }
  };

  it('lists a site’s runs with whether one may be started, starts one, reads it and removes it', async () => {
    const run = { uid: 'r1', state: 'running', steps: [], result: null, bundle: null };
    const { asked, client } = fake({ runs: [run], hosted, run, removed: 'r1' }, 202);
    expect(await listRuns(client, 's1')).toEqual({ runs: [run], hosted });
    expect((await startRun(client, 's1', 'Find the pricing page')).state).toBe('running');
    expect((await readRun(client, 'r1')).uid).toBe('r1');
    await removeRun(client, 'r1');
    expect(asked.map(one => [one.method, one.url.split('/ready')[1], one.body])).toEqual([
      ['GET', '/sites/s1/runs', undefined],
      ['POST', '/sites/s1/runs', { goal: 'Find the pricing page' }],
      ['GET', '/runs/r1', undefined],
      ['DELETE', '/runs/r1', undefined]
    ]);
  });

  it('says the service’s sentence for a site not proven, and a service that runs none', async () => {
    const refused = fake({ detail: 'example.com is not proven to be yours.' }, 403).client;
    await expect(startRun(refused, 's1', 'Find the pricing page')).rejects.toMatchObject({ status: 403, message: 'example.com is not proven to be yours.' });
    await expect(listRuns(fake({ detail: 'Not Found' }, 404).client, 's1')).rejects.toMatchObject({ name: 'ReadyRefused', status: 404 });
    await expect(listRuns(fake({ runs: [] }).client, 's1')).rejects.toThrow();
  });
});

describe('usage', () => {
  const usage = {
    day: '2026-12-15',
    resetsAt: '2026-12-16T00:00:00Z',
    audits: { used: 2, limit: 20 },
    journeys: { used: 0, limit: 30 },
    evaluations: { used: 1, limit: 20 },
    runs: { used: 3, limit: 10 },
    ownSites: { used: 1, limit: 5 },
    peerSites: { used: 0, limit: 10 }
  };

  it('reads what the day and the sites hold against their limits', async () => {
    const { asked, client } = fake({ usage });
    expect(await readUsage(client)).toEqual(usage);
    // A service that runs no goal by a model counts none: null, never zero.
    const { runs: _, ...without } = usage;
    expect((await readUsage(fake({ usage: without }).client)).runs).toBeNull();
    await expect(readUsage(fake({ usage: { ...usage, runs: {} } }).client)).rejects.toThrow('without its runs');
    expect(asked.map(one => [one.method, one.url.split('/ready')[1]])).toEqual([['GET', '/usage']]);
  });

  it('refuses a usage without one of its counts, and says a service that has no such route', async () => {
    await expect(readUsage(fake({ usage: { ...usage, journeys: {} } }).client)).rejects.toThrow('without its journeys');
    await expect(readUsage(fake({ detail: 'Not Found' }, 404).client)).rejects.toMatchObject({ name: 'ReadyRefused', status: 404 });
  });
});

describe('the readers', () => {
  const sites = [
    site({ uid: 'p', role: 'peer' }),
    site({ uid: 'a' }),
    site({ uid: 'b', latest: { uid: 'x', state: 'running' } as ReadySite['latest'] })
  ];

  it('keeps the caller’s own sites, and chooses the one asked or the first', () => {
    expect(ownSites(sites).map(one => one.uid)).toEqual(['a', 'b']);
    expect(chosenSite(sites, 'b')?.uid).toBe('b');
    expect(chosenSite(sites, 'p')?.uid).toBe('a');
    expect(chosenSite([], null)).toBeUndefined();
  });

  it('says whether an audit runs, and what changes when one starts or finishes', () => {
    expect(measuring(sites)).toBe(true);
    expect(measuring(sites.slice(0, 2))).toBe(false);
    expect(auditStamp(sites)).toBe('p::|a::|b:x:running');
  });

  it('says how a score moved, with two finished audits or more', () => {
    const point = (at: string, score: number) => ({ uid: at, at, score, scoreWithAgentServer: null, grade: 'C', trigger: 'person' as const });
    expect(scoreChange([point('d1', 50)])).toBeNull();
    expect(scoreChange([point('d1', 50), point('d2', 62), point('d3', 71)])).toEqual({ points: 21, since: 'd1' });
  });

  it('keeps the fixes an agent server closes', () => {
    const fix = (id: string, closedByAgentServer: boolean) => ({ id, closedByAgentServer }) as ReadyFix;
    expect(serverFixes([fix('llms-txt', true), fix('pricing', false)]).map(one => one.id)).toEqual(['llms-txt']);
  });
});
