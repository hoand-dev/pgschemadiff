# ADR-0013 — Flat `src/` layout: layers are top-level packages

- **Status:** Accepted
- **Date:** 2026-10-27
- **Deciders:** @hoand-dev, AI Engineering Team

## Context

The layers of ADR-0005 lived under one import package, `src/pgschemadiff/`.
The owner asked for the layers to sit directly in `src/`, without the
`pgschemadiff` directory.

## Decision

We will ship the five layer packages as top-level import packages:
`application`, `domain`, `infrastructure`, `presentation`, `shared`, each in
`src/<name>/` with its own `py.typed`.

- The distribution name stays `pgschemadiff`; console scripts `pgsd` and
  `pgschemadiff` point to `presentation.cli.main:app`.
- `__version__` moves to `shared/version.py` and is still read from the
  `pgschemadiff` distribution metadata.
- `python -m pgschemadiff` is removed; the console scripts replace it.
- import-linter lists the five packages as `root_packages`; the ADR-0005
  contracts are unchanged apart from the module names.

## Consequences

- Positive:
  - Shorter paths and imports (`from domain.models import Profile`).
- Negative:
  - The wheel installs five generic top-level names into `site-packages`.
    Any other installed distribution shipping `domain`, `shared`,
    `application`, `infrastructure` or `presentation` collides with it.
    Check this before the first PyPI publish (M6); if a collision is likely,
    revisit this ADR before publishing.
  - `python -m pgschemadiff` no longer works.
- Neutral:
  - Historical plans, specs and logs (`docs/plans/`, `docs/specs/`,
    `PROGRESS.md`, `REVIEW.md`, `TASK_INDEX.md`, `docs/migration.md`) keep
    the old `src/pgschemadiff/` paths as written at the time.

## Alternatives considered

- **Keep `src/pgschemadiff/`** — one unique import name, publishable as is;
  not chosen by the owner.
- **Single unique top-level name for the layers** — avoids collisions but
  is the layout this ADR replaces.

## References

- ADR-0005 (layers and import-linter contracts)
