/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { emphasis, fg, toneOf } from './format';
import type { Layer } from './types';

/** The four layers in the order an agent meets them: find, read, use, pay. */
export function Layers({
  layers,
  onPick,
}: {
  layers: Layer[];
  onPick: (layer: Layer) => void;
}) {
  return (
    <Box
      display="grid"
      sx={{
        gridTemplateColumns: ['1fr', '1fr 1fr', 'repeat(4, 1fr)'],
        gap: 3,
      }}
    >
      {layers.map((layer, index) => {
        const tone = toneOf(layer.percent);
        const counted = layer.checks.filter(
          check => check.status !== 'na' && check.status !== 'error',
        );
        const passed = counted.filter(check => check.status === 'pass').length;
        return (
          <Box
            key={layer.id}
            as="button"
            type="button"
            onClick={() => onPick(layer)}
            aria-label={`${layer.name}: show its checks`}
            sx={{
              all: 'unset',
              boxSizing: 'border-box',
              cursor: 'pointer',
              display: 'block',
              p: 3,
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
                display: 'block',
                fontSize: 0,
                color: 'fg.muted',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
              }}
            >
              {index + 1} · {layer.name}
            </Text>
            <Text
              sx={{ display: 'block', fontSize: 2, fontWeight: 600, mt: 1 }}
            >
              {layer.question}
            </Text>
            <Box display="flex" alignItems="baseline" mt={3} sx={{ gap: 2 }}>
              <Text
                sx={{
                  fontSize: 5,
                  fontWeight: 700,
                  lineHeight: 1,
                  fontVariantNumeric: 'tabular-nums',
                  color: fg(tone),
                }}
              >
                {layer.percent === null ? '–' : `${Math.round(layer.percent)}%`}
              </Text>
              <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                {layer.percent === null
                  ? 'nothing to measure'
                  : `${passed} of ${counted.length} checks`}
              </Text>
            </Box>
            <Box
              mt={2}
              height={6}
              borderRadius={3}
              overflow="hidden"
              sx={{ bg: 'neutral.muted' }}
            >
              <Box
                className="agent-ready-bar"
                height="100%"
                borderRadius={3}
                sx={{ bg: emphasis(tone) }}
                style={{ width: `${layer.percent ?? 0}%` }}
              />
            </Box>
          </Box>
        );
      })}
    </Box>
  );
}
