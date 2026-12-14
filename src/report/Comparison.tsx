/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Text } from '@primer/react';
import { ChevronRightIcon } from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import { gainText } from './format';
import {
  HEAD_SX,
  LAYERS,
  Percent,
  ScoreBar,
  layerPercent,
} from './Readings';
import type { Audit } from './types';

/** The auditors that read at least one of the sites, ours first. */
const auditorsOf = (audits: Audit[]): { id: string; name: string }[] => {
  const found = new Map<string, string>();
  audits.forEach(audit => {
    audit.reports.forEach(report => {
      if (!found.has(report.auditor)) {
        found.set(report.auditor, report.auditorName);
      }
    });
    Object.keys(audit.failures).forEach(name => {
      if (!found.has(name)) {
        found.set(name, name);
      }
    });
  });
  return [...found].map(([id, name]) => ({ id, name }));
};

/**
 * Several sites side by side, the readiest first: every auditor's score, the
 * four layers of our reading, and what each site should fix first.
 */
export function Comparison({
  audits,
  onPick,
}: {
  audits: Audit[];
  onPick: (domain: string) => void;
}) {
  const auditors = auditorsOf(audits);
  const sites = [...audits].sort(
    (a, b) =>
      b.reports[0].score - a.reports[0].score ||
      a.domain.localeCompare(b.domain),
  );
  // Ours and its four layers together; the other auditors' scores apart, on the right.
  const [own, ...others] = auditors;
  const columns = `28px minmax(200px, 2fr) minmax(110px, 1.1fr) repeat(4, minmax(96px, 0.9fr)) repeat(${others.length}, minmax(124px, 1.1fr)) 16px`;
  const best = sites[0];
  const last = sites[sites.length - 1];
  if (!own || !best || !last) {
    return null;
  }
  const gap = best.reports[0].score - last.reports[0].score;
  return (
    <Card border shadow="medium" display="block" p={4}>
      <Text sx={{ ...HEAD_SX, display: 'block' }}>
        Agent readiness · {sites.length} sites compared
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
        {gap === 0
          ? `All ${sites.length} sites score ${best.reports[0].score}.`
          : `${best.domain} leads with ${best.reports[0].score}, ${gap} ahead of ${last.domain}.`}
      </Text>
      <Text as="p" sx={{ color: 'fg.muted', fontSize: 2, m: 0, mb: 4 }}>
        The readiest site is first. The layers are {own.name}&apos;s reading
        {others.length > 0 ? '; the other auditors are on the right' : ''}. Pick a
        site to see its report.
      </Text>
      <Box overflowX="auto">
        <Box minWidth={680 + 140 * others.length}>
          <Box
            display="grid"
            px={3}
            pb={2}
            sx={{ gridTemplateColumns: columns, gap: 3 }}
          >
            <Text sx={HEAD_SX}>#</Text>
            <Text sx={HEAD_SX}>Site</Text>
            <Text sx={HEAD_SX}>{own.name}</Text>
            {LAYERS.map(layer => (
              <Text key={layer.id} sx={HEAD_SX}>
                {layer.name}
              </Text>
            ))}
            {others.map(auditor => (
              <Text key={auditor.id} sx={{ ...HEAD_SX, pl: 3 }}>
                {auditor.name}
              </Text>
            ))}
            <span />
          </Box>
          {sites.map((audit, index) => {
            const fix = audit.reports[0].topFixes[0];
            const failed = Object.keys(audit.failures);
            return (
              <Box
                key={audit.domain}
                as="button"
                type="button"
                onClick={() => onPick(audit.domain)}
                aria-label={`Show the report of ${audit.domain}`}
                sx={{
                  all: 'unset',
                  boxSizing: 'border-box',
                  cursor: 'pointer',
                  display: 'grid',
                  width: '100%',
                  gridTemplateColumns: columns,
                  gap: 3,
                  alignItems: 'center',
                  px: 3,
                  py: 3,
                  mb: 2,
                  border: '1px solid',
                  borderColor: 'border.default',
                  borderRadius: 2,
                  bg: 'canvas.default',
                  transition: 'border-color 120ms, transform 120ms',
                  ':hover': {
                    borderColor: 'accent.emphasis',
                    transform: 'translateY(-2px)',
                  },
                  ':focus-visible': {
                    outline: '2px solid',
                    outlineColor: 'accent.fg',
                    outlineOffset: 2,
                  },
                }}
              >
                <Text
                  sx={{
                    color: 'fg.muted',
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {index + 1}
                </Text>
                <Box minWidth={0}>
                  <Text
                    sx={{
                      display: 'block',
                      fontSize: 2,
                      fontWeight: 600,
                      overflowWrap: 'anywhere',
                    }}
                  >
                    {audit.domain}
                  </Text>
                  <Text
                    sx={{ display: 'block', fontSize: 0, color: 'fg.muted' }}
                  >
                    {fix
                      ? `Fix first: ${fix.name}${
                          gainText(fix.estScoreGain, fix.bonus)
                            ? ` (${gainText(fix.estScoreGain, fix.bonus)})`
                            : ''
                        }`
                      : 'Nothing stands out to fix.'}
                    {failed.length > 0 && ` · ${failed.join(', ')} did not run`}
                  </Text>
                </Box>
                <ScoreBar report={audit.reports[0]} />
                {LAYERS.map(layer => (
                  <Percent
                    key={layer.id}
                    value={layerPercent(audit.reports[0], layer.id)}
                  />
                ))}
                {others.map(auditor => (
                  <Box
                    key={auditor.id}
                    pl={3}
                    sx={{
                      borderLeft: '1px solid',
                      borderColor: 'border.default',
                    }}
                  >
                    <ScoreBar
                      report={audit.reports.find(
                        report => report.auditor === auditor.id,
                      )}
                    />
                  </Box>
                ))}
                <Text sx={{ color: 'fg.muted' }}>
                  <ChevronRightIcon size={16} />
                </Text>
              </Box>
            );
          })}
        </Box>
      </Box>
    </Card>
  );
}
