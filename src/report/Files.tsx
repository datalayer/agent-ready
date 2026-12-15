/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import { Label, Text } from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import type { FileState, SiteFile } from './types';

const stateWord: Record<FileState, string> = {
  drafted: 'drafted',
  published: 'published',
  not_drafted: 'not drafted',
};

const stateVariant: Record<FileState, 'success' | 'secondary' | 'attention'> =
  {
    drafted: 'success',
    published: 'secondary',
    not_drafted: 'attention',
  };

/** The files agents look for: drafted, already published, or not drafted, and why. */
export function Files({ files, url }: { files: SiteFile[]; url: string }) {
  if (files.length === 0) {
    return null;
  }
  return (
    <Card border display="block" p={4}>
      <Text as="h2" sx={{ fontSize: 3, fontWeight: 600, m: 0 }}>
        The files agents look for
      </Text>
      <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0 }}>
        Drafted from what the site shows, already published, or not drafted.
        <Text as="span" sx={{ fontFamily: 'mono' }}>
          {` agent ready generate-files ${url} `}
        </Text>
        writes the drafted ones.
      </Text>
      <Box as="ul" m={0} mt={3} p={0} sx={{ listStyle: 'none' }}>
        {files.map(file => (
          <Box
            as="li"
            key={file.path}
            display="grid"
            py={2}
            data-file-state={file.state}
            sx={{
              gridTemplateColumns: 'minmax(0, 1fr) auto',
              gap: 3,
              alignItems: 'start',
              borderTop: '1px solid',
              borderColor: 'border.muted',
            }}
          >
            <Box minWidth={0}>
              <Text
                sx={{
                  display: 'block',
                  fontFamily: 'mono',
                  fontWeight: 600,
                  overflowWrap: 'anywhere',
                }}
              >
                {file.url || file.path}
              </Text>
              <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
                {file.reason}
              </Text>
            </Box>
            <Label variant={stateVariant[file.state]}>
              {stateWord[file.state]}
            </Label>
          </Box>
        ))}
      </Box>
    </Card>
  );
}
