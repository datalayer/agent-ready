/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Label, Text } from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import { CopyButton } from './CopyButton';
import { gainText } from './format';
import type { Report } from './types';

/** What to fix first, each with the points it adds, and the prompt that fixes them. */
export function TopFixes({ report }: { report: Report }) {
  if (report.topFixes.length === 0) {
    return null;
  }
  const total = report.topFixes
    .filter(fix => !fix.bonus)
    .reduce((sum, fix) => sum + fix.estScoreGain, 0);
  return (
    <Card border display="block" p={4}>
      <Box
        display="flex"
        justifyContent="space-between"
        alignItems="flex-start"
        flexWrap="wrap"
        sx={{ gap: 3 }}
      >
        <Box>
          <Text as="h2" sx={{ fontSize: 3, fontWeight: 600, m: 0 }}>
            Fix these first
          </Text>
          <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
            Ranked by the points each adds
            {total >= 1
              ? `. Together: about +${Math.round(total)} points.`
              : '.'}
          </Text>
          {report.topFixes.some(fix => fix.closedByAgentServer) && (
            <Text
              as="p"
              sx={{ color: 'fg.muted', fontSize: 1, m: 0, mt: 1 }}
            >
              An agent server on the site closes the marked ones: it serves
              those files and endpoints for you.
            </Text>
          )}
        </Box>
        {report.fixPrompt && (
          <CopyButton text={report.fixPrompt} variant="primary">
            Copy the prompt for your coding agent
          </CopyButton>
        )}
      </Box>
      <Box as="ol" m={0} mt={3} p={0} sx={{ listStyle: 'none' }}>
        {report.topFixes.map((fix, index) => (
          <Box
            as="li"
            key={fix.id}
            display="grid"
            py={3}
            sx={{
              gridTemplateColumns: '40px 1fr auto',
              gap: 3,
              alignItems: 'start',
              borderTop: '1px solid',
              borderColor: 'border.muted',
            }}
          >
            <Text
              sx={{
                fontSize: 4,
                fontWeight: 700,
                lineHeight: 1,
                color: 'fg.subtle',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {index + 1}
            </Text>
            <Box>
              <Text sx={{ fontWeight: 600, display: 'block' }}>
                {fix.name}{' '}
                <Label variant="secondary" sx={{ ml: 1 }}>
                  {fix.layer}
                </Label>
                {fix.closedByAgentServer && (
                  <Label variant="success" sx={{ ml: 1 }}>
                    an agent server closes it
                  </Label>
                )}
              </Text>
              <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
                {fix.recommendation}
              </Text>
            </Box>
            <Text
              sx={{
                fontWeight: 700,
                color: 'success.fg',
                whiteSpace: 'nowrap',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {gainText(fix.estScoreGain, fix.bonus)}
            </Text>
          </Box>
        ))}
      </Box>
    </Card>
  );
}
