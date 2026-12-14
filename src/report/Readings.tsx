/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Text } from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import { emphasis, fg, toneOf } from './format';
import type { Audit, LayerId, Report } from './types';

export const LAYERS: { id: LayerId; name: string }[] = [
  { id: 'discovery', name: 'Discovery' },
  { id: 'accessibility', name: 'Accessibility' },
  { id: 'usability', name: 'Usability' },
  { id: 'payments', name: 'Payments' },
];

export const layerPercent = (
  report: Report | undefined,
  id: LayerId,
): number | null =>
  report?.layers.find(layer => layer.id === id)?.percent ?? null;

export const HEAD_SX = {
  fontSize: 0,
  color: 'fg.muted',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
} as const;

/** A layer's result as a number, colored by how good it is. */
export function Percent({ value }: { value: number | null }) {
  return (
    <Text
      sx={{
        fontVariantNumeric: 'tabular-nums',
        fontWeight: 600,
        color: fg(toneOf(value)),
      }}
    >
      {value === null ? '–' : `${Math.round(value)}%`}
    </Text>
  );
}

/** A score out of its maximum: the number, its grade and a bar. */
export function ScoreBar({ report }: { report: Report | undefined }) {
  if (!report) {
    return <Text sx={{ color: 'fg.muted' }}>–</Text>;
  }
  const percent = (100 * report.score) / report.scoreMax;
  const tone = toneOf(percent);
  return (
    <Box minWidth={0}>
      <Box display="flex" alignItems="baseline" sx={{ gap: 2 }}>
        <Text
          sx={{
            fontSize: 3,
            fontWeight: 700,
            lineHeight: 1.1,
            fontVariantNumeric: 'tabular-nums',
            color: fg(tone),
          }}
        >
          {report.score}
        </Text>
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
          / {report.scoreMax}
          {report.grade ? ` · ${report.grade}` : ''}
        </Text>
      </Box>
      <Box
        mt={1}
        height={4}
        borderRadius={3}
        overflow="hidden"
        sx={{ bg: 'neutral.muted' }}
      >
        <Box
          className="agent-ready-bar"
          height="100%"
          borderRadius={3}
          sx={{ bg: emphasis(tone) }}
          style={{ width: `${Math.max(0, Math.min(100, percent))}%` }}
        />
      </Box>
    </Box>
  );
}

const COLUMNS = 'minmax(140px, 1.4fr) minmax(110px, 1.2fr) repeat(4, 1fr)';

/**
 * Every auditor's reading of one site, side by side: the score and the four
 * layers. Picking a row shows that reading below.
 */
export function Readings({
  audit,
  shown,
  onPick,
}: {
  audit: Audit;
  shown: number;
  onPick: (index: number) => void;
}) {
  const failures = Object.entries(audit.failures);
  return (
    <Card border display="block" p={3}>
      <Text
        as="h2"
        sx={{ display: 'block', fontSize: 2, fontWeight: 600, m: 0, mb: 1 }}
      >
        The readings, side by side
      </Text>
      <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0, mb: 3 }}>
        Each auditor has its own checks and weights, so the scores differ.
        Pick one to see its reading below.
      </Text>
      <Box overflowX="auto">
        <Box minWidth={640}>
          <Box
            display="grid"
            px={3}
            pb={2}
            sx={{ gridTemplateColumns: COLUMNS, gap: 3 }}
          >
            <Text sx={HEAD_SX}>Auditor</Text>
            <Text sx={HEAD_SX}>Score</Text>
            {LAYERS.map(layer => (
              <Text key={layer.id} sx={HEAD_SX}>
                {layer.name}
              </Text>
            ))}
          </Box>
          {audit.reports.map((report, index) => (
            <Box
              key={report.auditor}
              as="button"
              type="button"
              onClick={() => onPick(index)}
              aria-pressed={index === shown}
              aria-label={`Show the reading of ${report.auditorName}`}
              sx={{
                all: 'unset',
                boxSizing: 'border-box',
                cursor: 'pointer',
                display: 'grid',
                width: '100%',
                gridTemplateColumns: COLUMNS,
                gap: 3,
                alignItems: 'center',
                px: 3,
                py: 2,
                mb: 1,
                border: '1px solid',
                borderColor:
                  index === shown ? 'accent.emphasis' : 'border.default',
                borderRadius: 2,
                bg: index === shown ? 'accent.subtle' : 'canvas.default',
                ':hover': { borderColor: 'accent.emphasis' },
                ':focus-visible': {
                  outline: '2px solid',
                  outlineColor: 'accent.fg',
                  outlineOffset: 2,
                },
              }}
            >
              <Box minWidth={0}>
                <Text sx={{ display: 'block', fontWeight: 600 }}>
                  {report.auditorName}
                </Text>
                <Text sx={{ display: 'block', fontSize: 0, color: 'fg.muted' }}>
                  {index === 0 ? 'from this machine' : 'external'}
                </Text>
              </Box>
              <ScoreBar report={report} />
              {LAYERS.map(layer => (
                <Percent
                  key={layer.id}
                  value={layerPercent(report, layer.id)}
                />
              ))}
            </Box>
          ))}
        </Box>
      </Box>
      {failures.map(([name, sentence]) => (
        <Text
          key={name}
          as="p"
          sx={{ color: 'attention.fg', fontSize: 1, m: 0, mt: 2 }}
        >
          {name} did not run: {sentence}
        </Text>
      ))}
    </Card>
  );
}
