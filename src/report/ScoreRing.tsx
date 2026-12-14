/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { emphasis, fg, toneOf } from './format';

const SIZE = 220;
const STROKE = 14;
const RADIUS = (SIZE - STROKE) / 2;
const LENGTH = 2 * Math.PI * RADIUS;

/** The score, drawn as the share of a ring it fills, with its grade. */
export function ScoreRing({
  score,
  scoreMax,
  grade,
}: {
  score: number;
  scoreMax: number;
  grade: string;
}) {
  const tone = toneOf((100 * score) / scoreMax);
  const filled = LENGTH * Math.max(0, Math.min(1, score / scoreMax));
  return (
    <Box
      position="relative"
      width={SIZE}
      height={SIZE}
      flexShrink={0}
      role="img"
      aria-label={`Score ${score} out of ${scoreMax}${grade ? `, grade ${grade}` : ''}`}
    >
      <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`}>
        <Box
          as="circle"
          cx={SIZE / 2}
          cy={SIZE / 2}
          r={RADIUS}
          fill="none"
          strokeWidth={STROKE}
          sx={{ stroke: 'border.muted' }}
        />
        <Box
          as="circle"
          className="agent-ready-ring"
          cx={SIZE / 2}
          cy={SIZE / 2}
          r={RADIUS}
          fill="none"
          strokeWidth={STROKE}
          strokeLinecap="round"
          strokeDasharray={`${filled} ${LENGTH}`}
          transform={`rotate(-90 ${SIZE / 2} ${SIZE / 2})`}
          style={{ ['--ring-length' as string]: `${LENGTH}` }}
          sx={{ stroke: emphasis(tone) }}
        />
      </svg>
      <Box
        position="absolute"
        display="flex"
        flexDirection="column"
        alignItems="center"
        justifyContent="center"
        sx={{ inset: 0 }}
      >
        <Text
          sx={{
            fontSize: 72,
            fontWeight: 700,
            lineHeight: 1,
            letterSpacing: '-0.04em',
            fontVariantNumeric: 'tabular-nums',
            color: fg(tone),
          }}
        >
          {score}
        </Text>
        <Text sx={{ fontSize: 1, color: 'fg.muted', mt: 1 }}>
          out of {scoreMax}
          {grade ? ` · grade ${grade}` : ''}
        </Text>
      </Box>
    </Box>
  );
}
