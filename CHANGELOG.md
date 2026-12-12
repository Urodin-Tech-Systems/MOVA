# Changelog

All notable changes to MOVA will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Project-wide CI foundation (CI-1): Django system and migration consistency
  checks, OpenAPI schema and report-only coverage artifacts, advisory
  dependency/security scanning, and Dependabot configuration.
- Increment 1.2 Slice A: Next.js same-origin authentication proxy, login page,
  session bootstrap, logout flow, and CSRF handling (PR #1).

### Changed

- GitHub Actions are pinned to immutable commit SHAs with version comments.

## [0.1.0] - unreleased

### Added

- Foundation 0.1 and Increment 1.1: Django + DRF backend foundations,
  identity/authorization model, PostgreSQL tenant isolation with RLS,
  audit foundations, and Next.js frontend scaffold.

No release tag has been created yet. The candidate release target is
`v0.2.0` after Increment 1.2.
