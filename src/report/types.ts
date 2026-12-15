/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/** The audit as the Python side writes it (`agent_ready.model`, `page_data`). */

export type Status = 'pass' | 'warning' | 'fail' | 'na' | 'error';

export type LayerId = 'discovery' | 'accessibility' | 'usability' | 'payments';

export interface Check {
  id: string;
  name: string;
  layer: LayerId;
  status: Status;
  score: number;
  maxScore: number;
  details: string;
  recommendation: string;
  tier: 'required' | 'recommended' | 'emerging';
  bonus: boolean;
  specUrl: string;
  naReason: string;
  estScoreGain: number;
  evidence: string[];
  /** Whether an agent server on the site would close this check. */
  closedByAgentServer: boolean;
}

export interface Layer {
  id: LayerId;
  name: string;
  question: string;
  weight: number;
  score: number;
  maxScore: number;
  /** 0 to 100, or null when nothing in the layer could be measured. */
  percent: number | null;
  checks: Check[];
}

export interface Fix {
  id: string;
  layer: LayerId;
  name: string;
  estScoreGain: number;
  bonus: boolean;
  recommendation: string;
  /** Whether an agent server on the site would close this fix. */
  closedByAgentServer: boolean;
}

export interface Report {
  auditor: string;
  auditorName: string;
  auditorVersion: string;
  url: string;
  finalUrl: string;
  domain: string;
  score: number;
  scoreMax: number;
  grade: string;
  verdict: string;
  summary: string;
  scannedAt: string;
  durationMs: number;
  layers: Layer[];
  topFixes: Fix[];
  notes: string[];
  reportUrl: string;
  /** A prompt for a coding agent, covering the top fixes. */
  fixPrompt: string;
  /** The score once an agent server closes what it can, or null when it adds nothing. */
  scoreWithAgentServer: number | null;
}

/** Where a file agents look for stands: drafted, already on the site, or not drafted. */
export type FileState = 'drafted' | 'published' | 'not_drafted';

export interface SiteFile {
  path: string;
  state: FileState;
  /** The sentence saying why. */
  reason: string;
  /** The address a drafted file is to be served at. */
  url: string;
}

export interface Audit {
  url: string;
  domain: string;
  /** Ours first, then the other auditors': an audit always has our own reading. */
  reports: [Report, ...Report[]];
  /** An auditor that could not run, and the sentence saying why. */
  failures: Record<string, string>;
  /** The files agents look for, drafted or not; empty when they were not asked for. */
  files: SiteFile[];
}

/** What the page is given: one site's audit, or several to compare. */
export interface Page {
  audits: Audit[];
  version: string;
}
