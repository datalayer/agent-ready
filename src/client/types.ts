/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * Agent Ready's records as Datalayer answers them. What a score is, which
 * fixes come first and what the engine found are the service's: a client
 * reads them, it never works them out.
 */

/** The four layers of an audit, as the engine names them. */
export type LayerKey = 'discovery' | 'accessibility' | 'usability' | 'payments';

/** A layer's result. */
export type LayerScore = { key: LayerKey; name: string; question: string; weight: number; percent: number | null };

/** A site is the caller's own, or one they compare theirs with. */
export type SiteRole = 'own' | 'peer';
export type AuditState = 'running' | 'done' | 'failed';

export type ReadyAuditSummary = {
  uid: string;
  siteUid: string;
  url: string;
  domain: string;
  state: AuditState;
  /** Why it failed; empty otherwise. */
  reason: string;
  score: number | null;
  /** The engine's score once an agent server serves the site; `null` when it would not raise it. */
  scoreWithAgentServer: number | null;
  grade: string;
  trigger: 'person' | 'weekly';
  createdAt: string;
  finishedAt: string | null;
};

export type ReadySite = {
  uid: string;
  url: string;
  domain: string;
  role: SiteRole;
  target: number | null;
  createdAt: string;
  auditStartedAt: string | null;
  latest: ReadyAuditSummary | null;
};

/** One check of an audit, as the engine reports it. */
export type ReadyCheck = {
  id: string;
  name: string;
  status: 'pass' | 'warning' | 'fail' | 'na' | 'error';
  score: number;
  maxScore: number;
  details: string;
  recommendation: string;
  estScoreGain: number;
  naReason?: string;
  specUrl?: string;
};

export type ReadyReportLayer = {
  id: LayerKey;
  name: string;
  question: string;
  weight: number;
  percent: number | null;
  checks: ReadyCheck[];
};

/** The engine's own report of an audit. */
export type ReadyReport = { score: number; grade: string; verdict: string; summary: string; notes: string[]; layers: ReadyReportLayer[] };

/** One audit in full: its record, the engine's report, its layers and its fixes. */
export type ReadyAudit = ReadyAuditSummary & {
  report: ReadyReport | null;
  layers: LayerScore[];
  fixes: ReadyFix[];
};

export type ReadyFix = {
  id: string;
  layer: LayerKey;
  name: string;
  status: string;
  gain: number;
  recommendation: string;
  bonus: boolean;
  specUrl: string;
  /** The engine says serving an agent server on the site closes it; else only the site's owner can. */
  closedByAgentServer: boolean;
};

/** The fixes of a site's newest finished audit, the most valuable first; no audit, no fixes. */
export type ReadyFixes = { fixes: ReadyFix[]; audit: ReadyAuditSummary | null };

/** A file's state, as the engine gives it: drafted, served by the site already, or not drafted. */
export type ReadyFileState = 'drafted' | 'published' | 'not_drafted';

export type ReadyFile = {
  path: string;
  url: string;
  state: ReadyFileState;
  says: string;
  mediaType: string;
  notes: string[];
};

/** The files drafted from a site's newest finished audit; `error` says why none could be. */
export type ReadyFiles = { files: ReadyFile[]; audit: ReadyAuditSummary | null; error: string };

/** A drafted file's body, as downloaded. */
export type ReadyFileBody = { name: string; mediaType: string; blob: Blob };

export type ReadyJourneyStep = {
  what: string;
  url: string;
  status: number;
  outcome: 'read' | 'empty' | 'blocked' | 'missing' | 'error';
  chars: number;
  seconds: number;
  note: string;
};

export type ReadyJourney = {
  uid: string;
  siteUid: string;
  url: string;
  agent: string;
  intent: string;
  /** Written `running` before it runs; `failed` with the `reason` when it could not. */
  state: 'running' | 'done' | 'failed';
  reason: string;
  verdict: string;
  blocked: boolean;
  createdAt: string;
  journey: { question: string; sentence: string; intentPicked: boolean; steps: ReadyJourneyStep[] } | null;
};

/** The agents a journey can be followed as, and the questions it can carry. */
export type ReadyJourneyOptions = { agents: string[]; intents: { key: string; question: string }[] };

/** One row of the comparison: a site, its newest finished audit and its layers. */
export type CompareRow = { site: ReadySite; audit: ReadyAuditSummary | null; layers: LayerScore[] };

export type HistoryPoint = {
  uid: string;
  at: string;
  score: number;
  /** The engine's score once an agent server serves the site; `null` when it would not raise it. */
  scoreWithAgentServer: number | null;
  grade: string;
  trigger: 'person' | 'weekly';
};

/** A site's finished audits over time, and whether it is audited each week. */
export type ReadyHistory = { site: ReadySite; points: HistoryPoint[]; weekly: boolean; nextAt: string | null };

/** One uploaded bundle of evaluation results, as listed: its counts, never its content. */
export type ReadyEvaluationSummary = {
  uid: string;
  siteUid: string;
  domain: string;
  generator: string;
  results: number;
  runs: number;
  graded: number;
  satisfied: number;
  createdAt: string;
};

/** A cell of a result: one goal, level and agent; runs satisfied out of runs graded. */
export type EvaluationCell = { goal: number; level: string; agent: string; satisfied: number; graded: number; again: number };

/** One result of a bundle as the service reads it with the engine: goals × levels × agents. */
export type EvaluationTable = {
  id: string;
  kind: 'run' | 'set';
  createdAt: string;
  goals: string[];
  agents: string[];
  levels: string[];
  repeat: number;
  cells: EvaluationCell[];
};

/** A check of a run as a judge agent graded it; `pass` is `null` when it could not be graded. */
export type EvaluationCheck = { name: string; instructions: string; pass: boolean | null; why: string; judge?: string | null };

/** How a run ended: satisfied, partly, not, or with no answer to grade. */
export type EvaluationVerdict = 'satisfied' | 'partial' | 'unsatisfied' | 'not_gradable';

/** What a step of a run came to: a page read or not, a request refused, the answer given, or the run stopped. */
export type EvaluationStepOutcome = 'read' | 'empty' | 'blocked' | 'missing' | 'error' | 'refused' | 'answered' | 'stopped';

/** One thing a run did on the site, in the shape of a journey's step: recorded by a run by a model, whose tools are the engine's. */
export type EvaluationStep = { what: string; url: string; status: number; outcome: EvaluationStepOutcome; chars: number; seconds: number; note: string };

/** One run of a result, as the engine records it; the prompt and the answer only in a bundle made with `--answers`. */
export type EvaluationRun = {
  n: number;
  /** The goal, counted from 1 in the result's `goals`. */
  goal: number;
  level: string;
  repeat: number;
  agent: string;
  /** The agent's exit code; absent when it never exited, or is no command line. */
  exitCode?: number | null;
  seconds: number;
  /** Why the agent gave no answer; empty when it answered. */
  error: string;
  /** Whether the answer cites a page of the site. */
  visited: boolean;
  citedUrls: string[];
  checks: EvaluationCheck[];
  verdict: EvaluationVerdict;
  prompt?: string;
  answer?: string;
  /** What the run did, step by step, when it recorded it (a run by a model). */
  steps?: EvaluationStep[];
};

/** One result of a bundle as the engine saved it: a run or a set, with its runs. */
export type EvaluationResult = {
  id: string;
  kind: 'run' | 'set';
  createdAt: string;
  site: string;
  brand?: string | null;
  goals: string[];
  agents: string[];
  levels: string[];
  repeat: number;
  notes?: string[];
  runs: EvaluationRun[];
};

/** The file `agent-ready run bundle` writes, as the service validated and kept it. */
export type EvaluationBundle = { format: 'agent-ready-results'; version: number; createdAt: string; generator: string; site: string; results: EvaluationResult[] };

/** One uploaded evaluation in full: its counts, its matrix and the bundle it was read from. */
export type ReadyEvaluation = ReadyEvaluationSummary & { matrix: EvaluationTable[]; bundle: EvaluationBundle };

/** Where a run by a model stands: going, ended with a result, or failed with its reason. */
export type ReadyRunState = 'running' | 'done' | 'failed';

/** A run of one goal by a model on one of the caller's proven websites, as listed. */
export type ReadyRunSummary = {
  uid: string;
  siteUid: string;
  domain: string;
  goal: string;
  state: ReadyRunState;
  /** Why it failed; empty otherwise. */
  reason: string;
  /** How it ended, once done; empty before. */
  verdict: EvaluationVerdict | '';
  /** The model that worked through it, as it answered. */
  model: string;
  stepCount: number;
  /** The tokens the model counted, sent and answered: what the run is billed from. */
  promptTokens: number;
  completionTokens: number;
  seconds: number;
  createdAt: string;
  finishedAt: string | null;
};

/**
 * One run in full: the hosts it may read, its steps as they stand, and once
 * it ended its result and the bundle an upload of it would be.
 */
export type ReadyRun = ReadyRunSummary & {
  hosts: string[];
  steps: EvaluationStep[];
  result: EvaluationResult | null;
  bundle: EvaluationBundle | null;
};

/** Whether a run may be started for a site (its domain proven by the caller), the sentence when not, and what bounds one. */
export type ReadyRunOffer = {
  proven: boolean;
  /** The proven host, or the site's own when it is not proven. */
  host: string;
  /** The hosts a run reads; empty when the site is not proven. */
  hosts: string[];
  says: string;
  model: string;
  limits: { perDay: number; turns: number; pages: number; seconds: number; tokens: number; goalChars: number };
};

/** A site's runs by a model, newest first, and whether a new one may be started. */
export type ReadyRuns = { runs: ReadyRunSummary[]; hosted: ReadyRunOffer };

/** What is used of something limited, and its limit. */
export type ReadyAllowance = { used: number; limit: number };

/**
 * What the caller used of their day (audits, journeys, runs, uploads: counted in UTC,
 * starting again at `resetsAt`) and of the sites they may have, each against
 * its limit.
 */
export type ReadyUsage = {
  day: string;
  resetsAt: string;
  audits: ReadyAllowance;
  journeys: ReadyAllowance;
  /** The runs by a model started today; `null` from a service that runs none. */
  runs: ReadyAllowance | null;
  evaluations: ReadyAllowance;
  ownSites: ReadyAllowance;
  peerSites: ReadyAllowance;
};
