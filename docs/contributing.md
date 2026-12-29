# Development

Install [mise](https://mise.jdx.dev/), review `mise.toml`, then run `mise install` and `mise run setup`.
`mise run check` checks the lock, Ruff, formatting, ty and tests. Use `mise run format` to apply formatting.
`mise run release:check` also builds strict docs and smoke-tests both distributions in isolated installations.
Run `mise run docs` for a local preview.

Prefer offline tests of observable decisions, Cloud requests and recovery across runs.
`mise run test:integration` needs FFmpeg with libmp3lame and ffprobe for the audio test.
With Docker and [act](https://nektosact.com/) installed, run `mise run ci:local` for the Linux jobs.

## Architecture

The domain planner is pure. Preparation rechecks measured durations before uploads. The runner persists the intended order before PATCH. Verification and recovery compare observed chapter IDs or the stored audio key. REST v2 can return `additionalData` as an object or serialized text. Keep opaque values on reused chapters.

## Releases

Configure GitHub environments `testpypi` and `pypi`, approval rules and Trusted Publishers for `release.yml` before any manual dispatch. Select a matching version tag. Deployment of docs uses Mike: `main` updates `dev`; stable releases update `latest`.
