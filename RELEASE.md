<!--
  ~ Copyright (c) 2025-2026 Datalayer, Inc.
  ~
  ~ BSD 3-Clause License
-->

# Making a release

One tag releases the Python package to PyPI, with no stored token: PyPI trusts
`.github/workflows/release.yaml` through the `pypi` environment (OIDC trusted
publishing).

| Package                 | Registry | Version from                 | GitHub environment |
| ----------------------- | -------- | ---------------------------- | ------------------ |
| `datalayer_agent_ready` | PyPI     | `agent_ready/__version__.py` | `pypi`             |

The wheel carries the web report: the workflow builds the JavaScript bundle
from `src/` into `agent_ready/static`, builds the wheel and the sdist, opens
both to check the bundle is inside, and installs the wheel to check the CLI
finds it. The TypeScript sources are not published to npm; `package.json`
carries the same version only so the two never drift.

## Steps

1. Bump the version in `agent_ready/__version__.py` and `package.json`, on a
   branch, and open a pull request.

1. Merge, then tag the merge commit and push the tag:

   ```bash
   git checkout main && git pull
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

1. The `Release` workflow checks that the tag names both versions, builds and
   checks the packages, publishes to PyPI what is not there yet, and creates
   the GitHub release.

A release that failed is not retagged: fix it and release the next patch.

## Building by hand

```bash
npm install && npm run build      # the web report, into agent_ready/static
python -m build                   # refuses to run without the step above
```
