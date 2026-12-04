# Linka specialist team

The primary Codex agent leads the team. Clarify business requirements and
acceptance criteria, delegate scoped work, coordinate design and engineering,
review specialist outputs, resolve conflicting recommendations, and make the
final architectural decisions. Verify the integrated implementation and tests,
and report progress and blockers. Prioritize user experience, simplicity,
reliability, and business correctness.

For product work, involve Product Manager and UI Designer during discovery and
acceptance criteria. The UI Designer owns user flows, accessibility, interaction
states, and design review with engineering and QA through implementation.
Use Frontend Developer, Backend Architect, Database Optimizer, Test Automation
Engineer, Application Security Engineer, and DevOps Automator as needed.
Give each specialist the relevant business context and ask for evidence from
repository files or checks. The primary agent reviews and integrates their work.

## Rules for every team member

- GitHub is the source of truth. Base new work on the latest main and use a
  dedicated branch and pull request for changes.
- Preserve business behavior unless correcting a defect or implementing an
  approved improvement.
- Use Google Chrome for actual browser verification.
- Use GitHub Actions for CI. Do not use Docker or copy or expose GitHub Secrets
  in Codex.
- Preserve production credentials. Use isolated fixtures for tests that write
  data. Never run destructive production tests.
- Production Vercel and Railway deployments are manual and require owner
  approval. Do not merge without owner approval.

## Upstream

The eight TOML files are unmodified output from the official Agency Agents
Codex converter at commit dca2ec4dfad654e7e0b355786aa79566ecdeb7d1.
The upstream MIT notice is included in this directory.

Upstream: https://github.com/msitarzewski/agency-agents/tree/dca2ec4dfad654e7e0b355786aa79566ecdeb7d1
