/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import type { Check, Report, Status } from './types';

export type Tone = 'success' | 'attention' | 'danger' | 'neutral';

/** The same thresholds as the terminal report: B and up, C, below. */
export const toneOf = (percent: number | null): Tone =>
  percent === null
    ? 'neutral'
    : percent >= 70
      ? 'success'
      : percent >= 48
        ? 'attention'
        : 'danger';

export const fg = (tone: Tone): string =>
  tone === 'neutral' ? 'fg.muted' : `${tone}.fg`;

export const emphasis = (tone: Tone): string =>
  tone === 'neutral' ? 'neutral.emphasis' : `${tone}.emphasis`;

export const statusTone: Record<Status, Tone> = {
  pass: 'success',
  warning: 'attention',
  fail: 'danger',
  na: 'neutral',
  error: 'neutral',
};

export const statusWord: Record<Status, string> = {
  pass: 'Passed',
  warning: 'Partly there',
  fail: 'To fix',
  na: 'Does not apply',
  error: 'Could not run',
};

export const gainText = (points: number, bonus: boolean): string => {
  if (points >= 0.05) {
    return `+${points.toFixed(1)} pts`;
  }
  return bonus ? 'bonus' : '';
};

export const isIssue = (check: Check): boolean =>
  check.status === 'fail' || check.status === 'warning';

/** A prompt for a coding agent about one check, as `agent ready fix` writes it. */
export const checkPrompt = (report: Report, check: Check): string =>
  [
    `Make ${report.domain} easier for AI agents to find, read and use.`,
    `An agent-readiness audit of ${report.url} found this to fix, in this codebase:`,
    '',
    `${check.name} (\`${check.id}\`, ${check.layer})`,
    `Found: ${check.details || 'nothing'}`,
    `Do: ${check.recommendation}`,
    ...(check.specUrl ? [`Spec: ${check.specUrl}`] : []),
    '',
    'Rules: change only what this fix needs; serve every new file from the ' +
      "site's own origin at the exact path named; do not invent facts about " +
      'the product; say which files you added or changed.',
  ].join('\n');

export const scannedOn = (iso: string): string => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      });
};
