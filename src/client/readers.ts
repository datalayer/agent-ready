/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * What a caller reads from Agent Ready's answers, without a page around it:
 * which sites are the caller's own, whether an audit runs, how a score moved,
 * which fixes an agent server closes, a cell of an evaluation, and whether a
 * chosen file is a bundle of results. Pure: nothing here fetches.
 */

import type { EvaluationCell, EvaluationTable, HistoryPoint, ReadyFix, ReadySite } from './types.js';

/** The engine's command line: how to install it. */
export const INSTALL_COMMAND = 'pip install datalayer-agent-ready';

/** The score a site aims for when its owner named none. */
export const DEFAULT_TARGET = 80;

/** The caller's own sites, oldest first, as the service lists them. */
export const ownSites = (sites: readonly ReadySite[]): ReadySite[] => sites.filter(site => site.role === 'own');

/** The own site an address names, else the first. */
export const chosenSite = (sites: readonly ReadySite[], asked: string | null): ReadySite | undefined => {
  const own = ownSites(sites);
  return own.find(site => site.uid === asked) ?? own[0];
};

/** Whether an audit of any of the sites is running now: a caller then asks again shortly. */
export const measuring = (sites: readonly ReadySite[]): boolean => sites.some(site => site.latest?.state === 'running');

/** What changes when an audit starts or finishes: the newest audit of each site and its state. */
export const auditStamp = (sites: readonly ReadySite[]): string =>
  sites.map(site => `${site.uid}:${site.latest?.uid ?? ''}:${site.latest?.state ?? ''}`).join('|');

/** How the score moved from the first finished audit to the last, or `null` with fewer than two. */
export const scoreChange = (points: readonly HistoryPoint[]): { points: number; since: string } | null => {
  const first = points[0];
  const last = points[points.length - 1];
  return points.length < 2 || !first || !last ? null : { points: last.score - first.score, since: first.at };
};

/** The fixes an agent server on the site closes, as the engine marks them. */
export const serverFixes = (fixes: readonly ReadyFix[]): ReadyFix[] => fixes.filter(fix => fix.closedByAgentServer);

/** The cell of a goal, level and agent, or `undefined` when the result has none. */
export const cellOf = (table: EvaluationTable, goal: number, level: string, agent: string): EvaluationCell | undefined =>
  table.cells.find(cell => cell.goal === goal && cell.level === level && cell.agent === agent);

/** The largest file an upload takes, as the service caps it. */
export const MAX_UPLOAD_KB = 256;

/** The bundle a chosen file holds, ready to send, or the sentence why it is not one. Checked again by the service. */
export function bundleOf(text: string, size: number): { bundle: unknown } | { refused: string } {
  if (size > MAX_UPLOAD_KB * 1024) {
    return { refused: `The file is larger than ${MAX_UPLOAD_KB} KB: bundle fewer results.` };
  }
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return { refused: 'The file is not JSON: upload the file agent ready run bundle writes.' };
  }
  if (!data || typeof data !== 'object' || (data as { format?: unknown }).format !== 'agent-ready-results') {
    return { refused: 'The file is not a bundle of results: upload the file agent ready run bundle writes.' };
  }
  return { bundle: data };
}
