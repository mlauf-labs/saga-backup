# AGENTS.md

The full guidance for AI coding agents (and humans) working in **SAGA Backup** lives in
**[CLAUDE.md](CLAUDE.md)**.

👉 **Read [CLAUDE.md](CLAUDE.md) before making any changes.** It covers the project overview,
tech stack, repository layout, commands, the archive format, key constraints (direct DB/S3
access kept in sync with the saga-core schema, ordered/destructive restore, SHA-256 integrity,
secrets via env), coding conventions, and the Git commit / branch / pull-request workflow
(`main` and `develop` are protected — use a feature branch + PR).
