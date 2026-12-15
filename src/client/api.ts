/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * Every route of Agent Ready on Datalayer, one function each: the caller's
 * sites, their audits, the fixes, the drafted files, the journeys, the
 * comparison, the history, the uploaded evaluations, the runs by a model and the caller's usage. Each takes the
 * client's options first; a refusal throws `ReadyRefused` with the service's
 * sentence, and an answer without what it is asked for is refused rather than
 * read as nothing.
 */

import { readyFetch, readyRequest, ReadyRefused, type ReadyClientOptions } from './http.js';
import type {
  CompareRow,
  ReadyAudit,
  ReadyAuditSummary,
  ReadyEvaluation,
  ReadyEvaluationSummary,
  ReadyFileBody,
  ReadyFiles,
  ReadyFixes,
  ReadyHistory,
  ReadyJourney,
  ReadyJourneyOptions,
  ReadyRun,
  ReadyRuns,
  ReadySite,
  ReadyUsage,
  SiteRole
} from './types.js';

const id = encodeURIComponent;

/** The routes, under `READY_BASE_PATH`. */
export const READY_PATHS = {
  sites: '/sites',
  site: (siteUid: string): string => `/sites/${id(siteUid)}`,
  siteAudits: (siteUid: string): string => `/sites/${id(siteUid)}/audits`,
  audits: (siteUid = ''): string => (siteUid ? `/audits?site=${id(siteUid)}` : '/audits'),
  audit: (auditUid: string): string => `/audits/${id(auditUid)}`,
  fixes: (siteUid: string): string => `/sites/${id(siteUid)}/fixes`,
  files: (siteUid: string): string => `/sites/${id(siteUid)}/files`,
  fileDownload: (siteUid: string, path: string): string => `/sites/${id(siteUid)}/files/download?path=${id(path)}`,
  journeyOptions: '/journeys/options',
  siteJourneys: (siteUid: string): string => `/sites/${id(siteUid)}/journeys`,
  journeys: (siteUid = ''): string => (siteUid ? `/journeys?site=${id(siteUid)}` : '/journeys'),
  compare: '/compare',
  history: (siteUid: string): string => `/sites/${id(siteUid)}/history`,
  siteEvaluations: (siteUid: string): string => `/sites/${id(siteUid)}/evaluations`,
  evaluation: (evaluationUid: string): string => `/evaluations/${id(evaluationUid)}`,
  siteRuns: (siteUid: string): string => `/sites/${id(siteUid)}/runs`,
  run: (runUid: string): string => `/runs/${id(runUid)}`,
  usage: '/usage'
} as const;

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

/** The list an answer holds under `key`; an answer without it is refused. */
function listOf<T>(answer: unknown, key: string): T[] {
  const held = record(answer)[key];
  if (!Array.isArray(held)) {
    throw new Error(`Agent Ready answered without its ${key}.`);
  }
  return held as T[];
}

/** The record an answer holds under `key`; an answer without it is refused. */
function oneOf<T>(answer: unknown, key: string): T {
  const held = record(answer)[key];
  if (held === null || typeof held !== 'object' || Array.isArray(held)) {
    throw new Error(`Agent Ready answered without its ${key}.`);
  }
  return held as T;
}

// --- sites ---------------------------------------------------------------------------------------

/** The caller's sites, their own and those they compare with, each with its newest audit. */
export async function listSites(client: ReadyClientOptions): Promise<ReadySite[]> {
  return listOf<ReadySite>(await readyRequest(client, READY_PATHS.sites), 'sites');
}

/** Add a site by its address: the caller's own, or a peer to compare with. */
export async function addSite(
  client: ReadyClientOptions,
  url: string,
  options: { role?: SiteRole; target?: number | null } = {}
): Promise<ReadySite> {
  const body = { url, role: options.role ?? 'own', ...(options.target == null ? {} : { target: options.target }) };
  return oneOf<ReadySite>(await readyRequest(client, READY_PATHS.sites, { method: 'POST', body }), 'site');
}

/** Set the score a site aims for; `null` clears it. */
export async function setSiteTarget(client: ReadyClientOptions, siteUid: string, target: number | null): Promise<ReadySite> {
  return oneOf<ReadySite>(await readyRequest(client, READY_PATHS.site(siteUid), { method: 'PATCH', body: { target } }), 'site');
}

/** Remove a site, with its audits. */
export async function removeSite(client: ReadyClientOptions, siteUid: string): Promise<void> {
  await readyRequest(client, READY_PATHS.site(siteUid), { method: 'DELETE' });
}

// --- audits --------------------------------------------------------------------------------------

/** Start an audit of a site: answered at once, `running`; read the sites again to see it finish. */
export async function startAudit(client: ReadyClientOptions, siteUid: string): Promise<ReadyAuditSummary> {
  return oneOf<ReadyAuditSummary>(await readyRequest(client, READY_PATHS.siteAudits(siteUid), { method: 'POST' }), 'audit');
}

/** The caller's audits, newest first; one site's when it is named. */
export async function listAudits(client: ReadyClientOptions, siteUid = ''): Promise<ReadyAuditSummary[]> {
  return listOf<ReadyAuditSummary>(await readyRequest(client, READY_PATHS.audits(siteUid)), 'audits');
}

/** One audit in full: the engine's report, its layers and its fixes. */
export async function readAudit(client: ReadyClientOptions, auditUid: string): Promise<ReadyAudit> {
  return oneOf<ReadyAudit>(await readyRequest(client, READY_PATHS.audit(auditUid)), 'audit');
}

/** The fixes of a site's newest finished audit, the most valuable first. */
export async function listFixes(client: ReadyClientOptions, siteUid: string): Promise<ReadyFixes> {
  const answer = await readyRequest(client, READY_PATHS.fixes(siteUid));
  return { fixes: listOf(answer, 'fixes'), audit: (record(answer).audit as ReadyAuditSummary | null | undefined) ?? null };
}

/** A site's finished audits over time. */
export async function readHistory(client: ReadyClientOptions, siteUid: string): Promise<ReadyHistory> {
  const answer = await readyRequest(client, READY_PATHS.history(siteUid));
  const said = record(answer);
  return {
    site: oneOf<ReadySite>(answer, 'site'),
    points: listOf(answer, 'points'),
    weekly: said.weekly === true,
    nextAt: typeof said.nextAt === 'string' ? said.nextAt : null
  };
}

/** The caller's sites side by side: each with its newest finished audit and its layers. */
export async function compareSites(client: ReadyClientOptions): Promise<CompareRow[]> {
  return listOf<CompareRow>(await readyRequest(client, READY_PATHS.compare), 'sites');
}

// --- files ---------------------------------------------------------------------------------------

/** The files agents look for, drafted from a site's newest finished audit. */
export async function listFiles(client: ReadyClientOptions, siteUid: string): Promise<ReadyFiles> {
  const answer = await readyRequest(client, READY_PATHS.files(siteUid));
  const said = record(answer);
  return {
    files: listOf(answer, 'files'),
    audit: (said.audit as ReadyAuditSummary | null | undefined) ?? null,
    error: typeof said.error === 'string' ? said.error : ''
  };
}

/** A drafted file's body: its name (the last part of its path), its media type and its bytes. */
export async function downloadFile(client: ReadyClientOptions, siteUid: string, path: string): Promise<ReadyFileBody> {
  const response = await readyFetch(client, READY_PATHS.fileDownload(siteUid, path));
  if (!response.ok) {
    throw new ReadyRefused(response.status, await response.json().catch(() => null));
  }
  const blob = await response.blob();
  return {
    name: path.replace(/\/+$/, '').split('/').pop() || 'file',
    mediaType: response.headers?.get('content-type') ?? blob.type ?? '',
    blob
  };
}

// --- journeys ------------------------------------------------------------------------------------

/** The agents a journey can be followed as, and the questions it can carry. */
export async function readJourneyOptions(client: ReadyClientOptions): Promise<ReadyJourneyOptions> {
  const answer = await readyRequest(client, READY_PATHS.journeyOptions);
  return { agents: listOf(answer, 'agents'), intents: listOf(answer, 'intents') };
}

/** Follow an agent on a site with a buyer's question; without an intent, the first the homepage links to. */
export async function runJourney(
  client: ReadyClientOptions,
  siteUid: string,
  options: { agent: string; intent?: string }
): Promise<ReadyJourney> {
  const body = { agent: options.agent, ...(options.intent ? { intent: options.intent } : {}) };
  return oneOf<ReadyJourney>(await readyRequest(client, READY_PATHS.siteJourneys(siteUid), { method: 'POST', body }), 'journey');
}

/** The caller's journeys, newest first; one site's when it is named. */
export async function listJourneys(client: ReadyClientOptions, siteUid = ''): Promise<ReadyJourney[]> {
  return listOf<ReadyJourney>(await readyRequest(client, READY_PATHS.journeys(siteUid)), 'journeys');
}

// --- evaluations ---------------------------------------------------------------------------------

/** Upload a bundle of evaluation results (the file `agent-ready run bundle` writes; see `bundleOf`). */
export async function uploadEvaluation(client: ReadyClientOptions, siteUid: string, bundle: unknown): Promise<ReadyEvaluationSummary> {
  return oneOf<ReadyEvaluationSummary>(
    await readyRequest(client, READY_PATHS.siteEvaluations(siteUid), { method: 'POST', body: bundle }),
    'evaluation'
  );
}

/** A site's uploaded evaluations, as listed: their counts. */
export async function listEvaluations(client: ReadyClientOptions, siteUid: string): Promise<ReadyEvaluationSummary[]> {
  return listOf<ReadyEvaluationSummary>(await readyRequest(client, READY_PATHS.siteEvaluations(siteUid)), 'evaluations');
}

/** One uploaded evaluation with its results, goals by levels by agents. */
export async function readEvaluation(client: ReadyClientOptions, evaluationUid: string): Promise<ReadyEvaluation> {
  return oneOf<ReadyEvaluation>(await readyRequest(client, READY_PATHS.evaluation(evaluationUid)), 'evaluation');
}

/** Remove an uploaded evaluation. */
export async function removeEvaluation(client: ReadyClientOptions, evaluationUid: string): Promise<void> {
  await readyRequest(client, READY_PATHS.evaluation(evaluationUid), { method: 'DELETE' });
}

// --- runs by a model -----------------------------------------------------------------------------

/**
 * A site's runs by a model, newest first, and whether a new one may be started
 * (`hosted.proven`, with the sentence when not). A service that runs none
 * refuses with 404 (`ReadyRefused`).
 */
export async function listRuns(client: ReadyClientOptions, siteUid: string): Promise<ReadyRuns> {
  const answer = await readyRequest(client, READY_PATHS.siteRuns(siteUid));
  return { runs: listOf(answer, 'runs'), hosted: oneOf(answer, 'hosted') };
}

/**
 * Start a run: a model works through the goal on the site, reading its pages
 * alone. Only for a site whose domain the caller has proven (403 otherwise);
 * the model is billed to the caller in credits (402 with none left). Answered
 * at once, still running: read it again with `readRun` until it ends.
 */
export async function startRun(client: ReadyClientOptions, siteUid: string, goal: string): Promise<ReadyRun> {
  return oneOf<ReadyRun>(await readyRequest(client, READY_PATHS.siteRuns(siteUid), { method: 'POST', body: { goal } }), 'run');
}

/** One run with its steps as they stand, and its result once it ended. */
export async function readRun(client: ReadyClientOptions, runUid: string): Promise<ReadyRun> {
  return oneOf<ReadyRun>(await readyRequest(client, READY_PATHS.run(runUid)), 'run');
}

/** Remove a run that ended. */
export async function removeRun(client: ReadyClientOptions, runUid: string): Promise<void> {
  await readyRequest(client, READY_PATHS.run(runUid), { method: 'DELETE' });
}

// --- usage ---------------------------------------------------------------------------------------

/** What the caller used of their day and of their sites, each against its limit; `runs` is `null` from a service that runs no goal by a model. */
export async function readUsage(client: ReadyClientOptions): Promise<ReadyUsage> {
  const usage = oneOf<ReadyUsage>(await readyRequest(client, READY_PATHS.usage), 'usage');
  const counted = (key: keyof ReadyUsage): void => {
    const held = record(usage[key]);
    if (typeof held.used !== 'number' || typeof held.limit !== 'number') {
      throw new Error(`Agent Ready answered its usage without its ${key}.`);
    }
  };
  for (const key of ['audits', 'journeys', 'evaluations', 'ownSites', 'peerSites'] as const) {
    counted(key);
  }
  // A service that runs no goal by a model counts none: said as such, never as zero.
  if (usage.runs === undefined || usage.runs === null) {
    return { ...usage, runs: null };
  }
  counted('runs');
  return usage;
}
