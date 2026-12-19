# Changelog

This file records changes that have reached the repository baseline. Detailed implementation history and test evidence are in IMPLEMENTATION_LOG.md. No release has been tagged.

## Unreleased

### Added

- Foundation 0.1: Django and DRF backend, Next.js frontend, PostgreSQL tenant isolation, audit foundations, Docker development setup and CI.
- Increment 1.1: authentication, verified tenant context and authorization foundation.
- Increment 1.2: authenticated application shell and organisation profile.
- D1: organisational units, placements, relationships, assignments and reporting lines.
- D2: unit scopes, permission inheritance, sensitive boundaries and role administration.
- D3.6b S1: delegation conversion provenance, preparation and linkage (PR #29).
- D3.6b S2: conversion activation, closure and legacy-authority handling (PR #30).

### Changed

- GitHub Actions workflows use immutable action commit SHAs with version comments.
- CI includes Django checks, migration consistency, OpenAPI validation, coverage artifacts and advisory dependency/security scanning.

## Release status

The repository has no release tag and MOVA has not been deployed or released. Version numbers should be assigned when a release is actually prepared, not used as placeholders for merged development increments.
