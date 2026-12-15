/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * The web report of agent-ready.
 *
 * Built into one script (`agent_ready/static/report.agent-ready.js`) that the
 * CLI's local server serves beside a page carrying the audit as JSON: the way
 * datalayer-core shows the page of `datalayer sign in`.
 */

import { useCallback, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Button,
  Flash,
  Link,
  LinkButton,
  Spinner,
  Text,
} from '@primer/react';
import {
  DownloadIcon,
  LinkExternalIcon,
  SyncIcon,
} from '@primer/octicons-react';
import {
  Box,
  Card,
  DatalayerLogoText,
  DatalayerThemeProvider,
  createThemeStore,
  themeConfigs,
  useSystemColorMode,
} from '@datalayer/primer-addons';
import { AppearanceControls } from '@datalayer/primer-addons/lib/components/appearance';
import { Checks } from './report/Checks';
import { Comparison } from './report/Comparison';
import { Files } from './report/Files';
import { Layers } from './report/Layers';
import { Readings } from './report/Readings';
import { ScoreRing } from './report/ScoreRing';
import { TopFixes } from './report/TopFixes';
import { scannedOn } from './report/format';
import type { Layer, Page, Report } from './report/types';

// Metal, following the system's color mode, as the sign-in page.
const useReportThemeStore = createThemeStore('datalayer-agent-ready-theme-v1', {
  colorMode: 'auto',
  theme: 'metal',
});

const MOTION = `
@keyframes agent-ready-ring { from { stroke-dasharray: 0 var(--ring-length); } }
@keyframes agent-ready-bar { from { width: 0; } }
@keyframes agent-ready-rise { from { opacity: 0; transform: translateY(8px); } }
.agent-ready-ring { animation: agent-ready-ring 900ms cubic-bezier(.2,.8,.2,1) both; }
.agent-ready-bar { animation: agent-ready-bar 700ms 200ms cubic-bezier(.2,.8,.2,1) both; }
.agent-ready-rise { animation: agent-ready-rise 400ms ease-out both; }
@media (prefers-reduced-motion: reduce) {
  .agent-ready-ring, .agent-ready-bar, .agent-ready-rise { animation: none; }
}
@media print {
  [data-no-print] { display: none !important; }
}
`;

const readPage = (): Page | null => {
  try {
    const script = document.getElementById('agent-ready-data');
    const page = JSON.parse(script?.textContent || 'null') as Page | null;
    return page &&
      page.audits.length > 0 &&
      page.audits.every(audit => audit.reports.length > 0)
      ? page
      : null;
  } catch {
    return null;
  }
};

function Hero({
  report,
  onPickLayer,
}: {
  report: Report;
  onPickLayer: (layer: Layer) => void;
}) {
  return (
    <Card border shadow="medium" display="block" p={4}>
      <Box
        display="flex"
        alignItems="center"
        flexWrap="wrap"
        sx={{ gap: 5 }}
        mb={4}
      >
        <ScoreRing
          score={report.score}
          scoreMax={report.scoreMax}
          grade={report.grade}
        />
        {report.scoreWithAgentServer !== null && (
          <Box data-testid="score-with-agent-server">
            <Text
              sx={{
                display: 'block',
                fontSize: 0,
                color: 'fg.muted',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
              }}
            >
              With an agent server
            </Text>
            <Text
              sx={{
                fontSize: 6,
                fontWeight: 700,
                lineHeight: 1.1,
                color: 'success.fg',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {report.scoreWithAgentServer}
            </Text>
            <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
              {` / ${report.scoreMax}`}
            </Text>
          </Box>
        )}
        <Box flex="1 1 320px" minWidth={0}>
          <Text
            sx={{
              display: 'block',
              fontSize: 0,
              color: 'fg.muted',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
            }}
          >
            Agent readiness · {report.auditorName}
          </Text>
          <Text
            as="h1"
            sx={{
              display: 'block',
              fontSize: 5,
              fontWeight: 600,
              lineHeight: 1.15,
              mt: 1,
              mb: 2,
            }}
          >
            {report.verdict || `${report.domain} scores ${report.score}.`}
          </Text>
          {report.summary && (
            <Text as="p" sx={{ color: 'fg.muted', fontSize: 2, m: 0 }}>
              {report.summary}
            </Text>
          )}
          <Text as="p" sx={{ color: 'fg.subtle', fontSize: 0, mt: 2, mb: 0 }}>
            <Link href={report.finalUrl || report.url} target="_blank">
              {report.finalUrl || report.url}
            </Link>
            {report.scannedAt && ` · audited ${scannedOn(report.scannedAt)}`}
            {report.durationMs > 0 &&
              ` in ${(report.durationMs / 1000).toFixed(1)} s`}
          </Text>
        </Box>
      </Box>
      {report.notes.map(note => (
        <Flash key={note} variant="warning" sx={{ mb: 3 }}>
          {note}
        </Flash>
      ))}
      <Layers layers={report.layers} onPick={onPickLayer} />
    </Card>
  );
}

function ReportApp({ initial }: { initial: Page }) {
  const [page, setPage] = useState(initial);
  // The site whose report is shown; none shows the comparison of several.
  const [site, setSite] = useState<string | null>(
    initial.audits.length === 1 ? (initial.audits[0]?.domain ?? null) : null,
  );
  const [shown, setShown] = useState(0);
  const [scanning, setScanning] = useState(false);
  const [problem, setProblem] = useState('');
  const { colorMode, theme: themeVariant } = useReportThemeStore();
  const systemMode = useSystemColorMode();
  const logoMode = colorMode === 'auto' ? systemMode : colorMode;
  const cfg = themeConfigs[themeVariant];
  const several = page.audits.length > 1;
  const audit =
    page.audits.find(one => one.domain === site) ??
    (several ? null : page.audits[0]);
  const report = audit ? (audit.reports[shown] ?? audit.reports[0]) : null;
  const download = audit ? `?site=${encodeURIComponent(audit.domain)}` : '';

  const auditAgain = useCallback(async () => {
    setScanning(true);
    setProblem('');
    try {
      const response = await fetch('/audit', { method: 'POST' });
      const body = await response.json();
      if (!response.ok) {
        throw new Error(body?.error || 'The audit could not run again.');
      }
      setPage(body as Page);
    } catch (error) {
      setProblem(
        error instanceof Error
          ? error.message
          : 'The audit could not run again.',
      );
    } finally {
      setScanning(false);
    }
  }, []);

  const showLayer = useCallback((layer: Layer) => {
    document
      .getElementById(`layer-${layer.id}`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, []);

  const showSite = useCallback((domain: string | null) => {
    setSite(domain);
    setShown(0);
    window.scrollTo({ top: 0 });
  }, []);

  return (
    <DatalayerThemeProvider
      colorMode={colorMode}
      theme={cfg.primerTheme}
      themeStyles={cfg.themeStyles}
    >
      <style>{MOTION}</style>
      <Box minHeight="100vh" bg="canvas.subtle" color="fg.default">
        <Box maxWidth={1120} mx="auto" px={[3, 4]} py={4}>
          <Box
            as="header"
            display="flex"
            alignItems="center"
            justifyContent="space-between"
            flexWrap="wrap"
            mb={4}
            sx={{ gap: 3 }}
          >
            <Box display="flex" alignItems="center" sx={{ gap: 3 }}>
              <DatalayerLogoText
                size={24}
                inverse
                variant={themeVariant}
                colorMode={logoMode}
              />
              <Text sx={{ color: 'fg.muted' }}>Agent Ready</Text>
            </Box>
            <Box
              display="flex"
              alignItems="center"
              flexWrap="wrap"
              sx={{ gap: 2 }}
              data-no-print=""
            >
              <Button
                leadingVisual={scanning ? Spinner : SyncIcon}
                onClick={auditAgain}
                disabled={scanning}
              >
                {scanning ? 'Auditing…' : 'Audit again'}
              </Button>
              <LinkButton
                href={`/report.md${download}`}
                download=""
                leadingVisual={DownloadIcon}
              >
                Markdown
              </LinkButton>
              <LinkButton
                href={`/report.json${download}`}
                download=""
                leadingVisual={DownloadIcon}
              >
                JSON
              </LinkButton>
              <AppearanceControls
                layout="inline"
                useStore={useReportThemeStore}
              />
            </Box>
          </Box>

          <Box mb={4} data-testid="report-subject">
            <Text
              sx={{
                display: 'block',
                color: 'fg.muted',
                fontSize: 1,
                mb: 1,
              }}
            >
              {audit ? 'Agent readiness of' : 'Agent readiness, compared'}
            </Text>
            <Text
              as="p"
              sx={{
                m: 0,
                fontSize: [5, 6],
                fontWeight: 600,
                lineHeight: 1.15,
                overflowWrap: 'anywhere',
              }}
            >
              {audit ? audit.domain : `${page.audits.length} sites`}
            </Text>
            {audit && (
              <Link
                href={audit.url}
                target="_blank"
                rel="noreferrer"
                sx={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 1,
                  mt: 1,
                  fontSize: 1,
                  overflowWrap: 'anywhere',
                }}
              >
                {audit.url}
                <LinkExternalIcon size={14} />
              </Link>
            )}
          </Box>

          {problem && (
            <Flash variant="danger" sx={{ mb: 3 }}>
              {problem}
            </Flash>
          )}

          {several && (
            <Box
              as="nav"
              aria-label="The sites of this report"
              display="flex"
              alignItems="center"
              flexWrap="wrap"
              mb={3}
              sx={{ gap: 2 }}
              data-no-print=""
            >
              <Button
                size="small"
                variant={audit ? 'default' : 'primary'}
                onClick={() => showSite(null)}
              >
                Comparison
              </Button>
              {page.audits.map(one => (
                <Button
                  key={one.domain}
                  size="small"
                  variant={one.domain === audit?.domain ? 'primary' : 'default'}
                  onClick={() => showSite(one.domain)}
                >
                  {`${one.domain} · ${one.reports[0].score}`}
                </Button>
              ))}
            </Box>
          )}

          {!audit && (
            <Box className="agent-ready-rise">
              <Comparison audits={page.audits} onPick={showSite} />
            </Box>
          )}

          {audit && report && (
            <Box
              key={`${audit.domain}-${report.auditor}-${report.scannedAt}`}
              className="agent-ready-rise"
              display="flex"
              flexDirection="column"
              sx={{ gap: 4 }}
            >
              {(audit.reports.length > 1 ||
                Object.keys(audit.failures).length > 0) && (
                <Readings audit={audit} shown={shown} onPick={setShown} />
              )}
              <Hero report={report} onPickLayer={showLayer} />
              <TopFixes report={report} />
              {shown === 0 && <Files files={audit.files} url={audit.url} />}
              <Checks report={report} />
              {report.reportUrl && (
                <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
                  <Link
                    href={report.reportUrl}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {report.auditorName}&apos;s own report{' '}
                    <LinkExternalIcon size={12} />
                  </Link>
                </Text>
              )}
            </Box>
          )}
          <Text as="p" sx={{ color: 'fg.muted', fontSize: 0, m: 0, mt: 4 }}>
            Agent readiness is how well an AI agent can find, read, use and pay
            a site. A check that does not apply is left out; a bonus check only
            ever adds. Fix the top of the list, publish, audit again. Agent
            Ready {page.version}, by Datalayer.
          </Text>
        </Box>
      </Box>
    </DatalayerThemeProvider>
  );
}

const rootElement = document.getElementById('root');
const page = readPage();
if (rootElement && page) {
  createRoot(rootElement).render(<ReportApp initial={page} />);
} else if (rootElement) {
  rootElement.textContent =
    'This page has no audit to show. Run `agent ready report <url>` again.';
}
