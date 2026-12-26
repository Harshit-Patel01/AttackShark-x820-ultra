# v1.2.5 commit record

**The user authorized committing, pushing and publishing v1.2.5 on 2026-12-27.**

Recovery, battery and side-strip changes were staged separately using reviewed
hunks in shared files. Generated JSON and downloaded vendor bundles are excluded.

## Side-strip correction (supersedes the failed sync implementation)

Commit: `e9d489e`.

```text
fix(lighting): restrict side-strip effects to verified model capabilities

Use model-specific X820 layouts for revisions 3461 and 3922, not the generic
base-class sync table. Expose only side modes 0..5 and reject unsupported
writes before touching HID or capture. Label previously stored unsupported
modes and keep their raw readbacks available for diagnostics.
Adopt dynamic streams from main-key selections only and preserve them during
supported side-strip changes. Add capability, API and UI regression tests.
Document the failed initial hardware test and corrected source evidence.

Validation: initial side-strip sync test failed on device 3922 over 2.4G.
Corrective build: rebuilt with user approval and verified offline.
```

Scope: side-lighting hunks in `butler/core.py`, `butler/server.py`, `web/app.js`,
`web/index.html`, `tests/test_reliability.py`, `README.md`, `HANDOFF.md`,
`docs/PROTOCOL.md`; new `tests/test_side_lighting.py`,
`tests/test_side_lighting_ui.js`, `docs/SIDE_LIGHTING_RESEARCH.md` and this plan.
No generated JSON files or downloaded vendor bundles.

The initial side-strip hardware test failed. Do not describe this release as
adding side-strip sync, or claim further hardware tests were run by the agent.

## Earlier battery work (separate)

Commit: `98dc5fb`.

```text
feat(status): show receiver-reported keyboard battery on Overview

Read and validate battery percentage from the 2.4G receiver status reply.
Return null for wired, unsupported or unavailable readings.
Add the responsive battery card and protocol/UI regression coverage.
```

## Earlier recovery work (separate; review existing changes first)

Commit: `1b5c876`.

```text
fix(effects): recover dynamic streams after capture and device interruptions

Retry capture/HID failures and recover after long scheduling gaps.
Follow default audio-output changes and retry startup adoption.
Expose recovery state with mocked regression coverage.
```

Build artifacts stay out of Git. `Harmony.zip` is attached to the GitHub release.

## Version preparation

```text
chore(release): publish Harmony v1.2.5

Use the package version as the API/UI version source.
Document recovery, battery and side-strip changes in the release notes.
Run both browser renderer tests in the Windows checks workflow.
Publish with explicit user approval and document hardware-validation limits.
```

Version **1.2.5** is the package/API/UI version. The `v1.2.5` release tag targets
the version/documentation commit after the implementation commits above.
Release page: <https://github.com/Harshit-Patel01/AttackShark-x820-ultra/releases/tag/v1.2.5>.
