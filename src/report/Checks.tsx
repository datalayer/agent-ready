/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { useMemo, useState } from 'react';
import {
  Label,
  Link,
  SegmentedControl,
  Text,
  TextInput,
} from '@primer/react';
import {
  AlertFillIcon,
  CheckCircleFillIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  DashIcon,
  SearchIcon,
  XCircleFillIcon,
} from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import { CopyButton } from './CopyButton';
import {
  checkPrompt,
  fg,
  gainText,
  isIssue,
  statusTone,
  statusWord,
} from './format';
import type { Check, Layer, Report, Status } from './types';

type Filter = 'issues' | 'passed' | 'skipped' | 'all';

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'issues', label: 'To fix' },
  { id: 'passed', label: 'Passed' },
  { id: 'skipped', label: 'Not counted' },
  { id: 'all', label: 'All' },
];

const ORDER: Record<Status, number> = {
  fail: 0,
  warning: 1,
  error: 2,
  pass: 3,
  na: 4,
};

const matches = (check: Check, filter: Filter): boolean =>
  filter === 'all' ||
  (filter === 'issues' && isIssue(check)) ||
  (filter === 'passed' && check.status === 'pass') ||
  (filter === 'skipped' && (check.status === 'na' || check.status === 'error'));

function StatusIcon({ status }: { status: Status }) {
  const Icon =
    status === 'pass'
      ? CheckCircleFillIcon
      : status === 'fail'
        ? XCircleFillIcon
        : status === 'warning'
          ? AlertFillIcon
          : DashIcon;
  return (
    <Box
      as="span"
      display="inline-flex"
      sx={{ color: fg(statusTone[status]) }}
      title={statusWord[status]}
    >
      <Icon size={16} aria-label={statusWord[status]} />
    </Box>
  );
}

function CheckRow({ report, check }: { report: Report; check: Check }) {
  const [open, setOpen] = useState(false);
  const found = check.status === 'na' ? check.naReason : check.details;
  const gain = isIssue(check) ? gainText(check.estScoreGain, check.bonus) : '';
  return (
    <Box
      as="li"
      sx={{ borderTop: '1px solid', borderColor: 'border.muted' }}
      data-check={check.id}
    >
      <Box
        as="button"
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        sx={{
          all: 'unset',
          boxSizing: 'border-box',
          cursor: 'pointer',
          width: '100%',
          display: 'grid',
          gridTemplateColumns: '16px 20px minmax(0, 2fr) minmax(0, 3fr) auto',
          gap: 2,
          alignItems: 'start',
          py: 2,
          px: 1,
          ':hover': { bg: 'canvas.subtle' },
          ':focus-visible': {
            outline: '2px solid',
            outlineColor: 'accent.fg',
            outlineOffset: -2,
          },
        }}
      >
        <Box as="span" sx={{ color: 'fg.muted', display: 'inline-flex' }}>
          {open ? (
            <ChevronDownIcon size={16} />
          ) : (
            <ChevronRightIcon size={16} />
          )}
        </Box>
        <StatusIcon status={check.status} />
        <Box as="span">
          <Text sx={{ fontWeight: 600 }}>{check.name}</Text>
          {(check.bonus || check.tier === 'required') && (
            <Label
              size="small"
              variant={check.bonus ? 'secondary' : 'accent'}
              sx={{ ml: 2 }}
            >
              {check.tier === 'emerging'
                ? 'emerging'
                : check.bonus
                  ? 'bonus'
                  : 'required'}
            </Label>
          )}
          {check.closedByAgentServer && isIssue(check) && (
            <Label size="small" variant="success" sx={{ ml: 2 }}>
              an agent server closes it
            </Label>
          )}
        </Box>
        <Text sx={{ color: 'fg.muted', fontSize: 1 }}>{found}</Text>
        <Text
          sx={{
            fontSize: 1,
            fontWeight: 600,
            color: 'success.fg',
            whiteSpace: 'nowrap',
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          {gain}
        </Text>
      </Box>
      {open && (
        <Box
          pl={6}
          pr={2}
          pb={3}
          display="flex"
          flexDirection="column"
          sx={{ gap: 2 }}
        >
          {check.recommendation && (
            <Box>
              <Text
                sx={{
                  display: 'block',
                  fontSize: 0,
                  color: 'fg.muted',
                  textTransform: 'uppercase',
                  letterSpacing: '0.08em',
                }}
              >
                What to do
              </Text>
              <Text>{check.recommendation}</Text>
            </Box>
          )}
          <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
            <Text sx={{ fontFamily: 'mono' }}>{check.id}</Text> ·{' '}
            {Math.round(check.score * 10) / 10} of {check.maxScore} points
            {check.specUrl && (
              <>
                {' · '}
                <Link href={check.specUrl} target="_blank" rel="noreferrer">
                  the spec
                </Link>
              </>
            )}
          </Text>
          {check.evidence.length > 0 && (
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              Read:{' '}
              {check.evidence.map((url, index) => (
                <span key={url}>
                  {index > 0 && ', '}
                  <Link href={url} target="_blank" rel="noreferrer">
                    {url.replace(/^https?:\/\//, '')}
                  </Link>
                </span>
              ))}
            </Text>
          )}
          {isIssue(check) && (
            <Box>
              <CopyButton text={checkPrompt(report, check)} size="small">
                Copy a prompt for this fix
              </CopyButton>
            </Box>
          )}
        </Box>
      )}
    </Box>
  );
}

function LayerChecks({
  report,
  layer,
  checks,
}: {
  report: Report;
  layer: Layer;
  checks: Check[];
}) {
  return (
    <Box id={`layer-${layer.id}`} mt={4} sx={{ scrollMarginTop: 16 }}>
      <Box display="flex" alignItems="baseline" sx={{ gap: 2 }}>
        <Text as="h3" sx={{ fontSize: 2, fontWeight: 600, m: 0 }}>
          {layer.name}
        </Text>
        <Text sx={{ color: 'fg.muted', fontSize: 1 }}>{layer.question}</Text>
      </Box>
      {checks.length === 0 ? (
        <Text sx={{ color: 'fg.muted', fontSize: 1 }}>Nothing here.</Text>
      ) : (
        <Box as="ul" m={0} mt={2} p={0} sx={{ listStyle: 'none' }}>
          {checks.map(check => (
            <CheckRow key={check.id} report={report} check={check} />
          ))}
        </Box>
      )}
    </Box>
  );
}

/** Every check, by layer: what was found, what to do, and a prompt to do it. */
export function Checks({ report }: { report: Report }) {
  const [filter, setFilter] = useState<Filter>('issues');
  const [query, setQuery] = useState('');
  const counts = useMemo(() => {
    const all = report.layers.flatMap(layer => layer.checks);
    return Object.fromEntries(
      FILTERS.map(({ id }) => [
        id,
        all.filter(check => matches(check, id)).length,
      ]),
    ) as Record<Filter, number>;
  }, [report]);
  const words = query.trim().toLowerCase();
  return (
    <Card border display="block" p={4}>
      <Box
        display="flex"
        justifyContent="space-between"
        alignItems="center"
        flexWrap="wrap"
        sx={{ gap: 3 }}
      >
        <Text as="h2" sx={{ fontSize: 3, fontWeight: 600, m: 0 }}>
          Every check
        </Text>
        <Box display="flex" flexWrap="wrap" sx={{ gap: 2 }}>
          <TextInput
            leadingVisual={SearchIcon}
            aria-label="Find a check"
            placeholder="Find a check"
            value={query}
            onChange={event => setQuery(event.target.value)}
          />
          <SegmentedControl
            aria-label="Which checks to show"
            onChange={index => setFilter(FILTERS[index]?.id ?? 'issues')}
          >
            {FILTERS.map(({ id, label }) => (
              <SegmentedControl.Button key={id} selected={filter === id}>
                {`${label} ${counts[id]}`}
              </SegmentedControl.Button>
            ))}
          </SegmentedControl>
        </Box>
      </Box>
      {report.layers.map(layer => (
        <LayerChecks
          key={layer.id}
          report={report}
          layer={layer}
          checks={layer.checks
            .filter(check => matches(check, filter))
            .filter(
              check =>
                !words ||
                `${check.name} ${check.id} ${check.details}`
                  .toLowerCase()
                  .includes(words),
            )
            .sort(
              (a, b) =>
                ORDER[a.status] - ORDER[b.status] ||
                b.estScoreGain - a.estScoreGain,
            )}
        />
      ))}
    </Card>
  );
}
