# Documentation contents

[Documentation contents](contents.md) is the index for typos-config-builder's
documentation set.

## Project guides

- [User guide](users-guide.md) explains pinned invocation, the `gate`
  workflow, consumer files, the overlay, drift checking, and phrase-check
  building blocks.
- [Developer guide](developers-guide.md) explains the implementation contract,
  quality baseline, and change discipline.
- [Migration guide for 0.1.0](migration-guide-0-1-0.md) explains how a
  consumer replaces a vendored generator and phrase-check script with the
  `gate` command.
- [Migration guide for 0.1.2](migration-guide-0-1-2.md) explains how a
  consumer adopts `[patterns] markdown_only` to confine an ignore expression to
  Markdown.
- [Migration guide for 0.1.4](migration-guide-0-1-4.md) explains how a
  consumer adopts the containment and size bounds the phrase check now applies,
  and the fixed skip and failure metrics it publishes.
- [Migration guide for 0.1.5](migration-guide-0-1-5.md) explains what a gate
  run now does when the shared dictionary cannot be downloaded.
- [AGENTS.md spelling block](agents-md-spelling.md) holds the canonical text
  every consumer copies into its `AGENTS.md` to document the gate.
- [Repository layout](repository-layout.md) maps the package, tests,
  documentation, and consumer-owned files.
- [Documentation style guide](documentation-style-guide.md) defines the
  spelling, structure, Markdown, Architecture Decision Record (ADR), Request
  for Comments (RFC), and roadmap conventions used by this documentation set.

## Design and decisions

- [typos-config-builder design](typos-config-builder-design.md) defines the
  deterministic generation pipeline and its deliberate boundaries.
- [ADR 0001: Keep the builder focused](adrs/adr-0001-keep-the-builder-focused.md)
  records why rollout, harvesting, and tool orchestration remain out of scope.
- [ADR 0002: Windows phrase-file handles](adrs/adr-0002-open-windows-phrase-inputs-with-relative-handles.md)
  records the relative-handle opening boundary for Windows phrase inputs.
- [ADR 0003: Select phrase inputs before reading](adrs/adr-0003-select-phrase-inputs-before-reading.md)
  records why the phrase policy is applied to a tracked path before its text is
  read.
- [ADR 0004: Fall back to the committed configuration](adrs/adr-0004-fall-back-to-the-committed-configuration.md)
  records what a run checks against when the shared dictionary cannot be
  downloaded and is not cached.

## Engineering practice

- [Complexity antipatterns and refactoring strategies](complexity-antipatterns-and-refactoring-strategies.md)
  explains cognitive complexity, the bumpy-road antipattern, and refactoring
  approaches for maintainable code.
- [Local validation of GitHub Actions with act and pytest](local-validation-of-github-actions-with-act-and-pytest.md)
  explains how to validate workflow behaviour locally before relying on remote
  Continuous Integration (CI) runs.
- [Scripting standards](scripting-standards.md) explains the preferred Python
  scripting stack, command execution patterns, and test expectations for helper
  scripts.
