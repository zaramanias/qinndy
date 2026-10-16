# qinndy

Repository: the qinndy checkout containing this file.
Start with `CURRENT_STATE.md`; consult the local consolidation report if present.

## Product and platforms

Receipt image → local mobile OCR → platform-neutral OCR DTO → Linux backend parsing → preview/confirm → persisted expense/items/evidence → history/Assistant.
iOS uses Apple Vision; Android uses bundled Google ML Kit. Production server OCR is disabled.
Canonical Linux release allowlist: `deployment/linux/runtime_manifest.txt`. Training and diagnostics are outside production runtime.

## Safety and development

- Preserve existing dirty/user changes. Inspect status first; shared checkout history does not require merges between chats.
- No reset, restore, clean, stash, merge/rebase/cherry-pick or destructive cleanup without an explicit task authorizing it. Untracked does not mean disposable.
- Run targeted tests only. The user runs the full suite and makes commits.
- Production actions require an explicit user instruction. Do not independently SSH, deploy, restart, migrate, backfill or change production data/configuration.
- Production uses one env file: `/etc/qinndy/.env`. Never expose secrets or add secret files to Git. Do not read or change signing key material.
- Keep production `QINNDY_OCR_ENGINE=disabled`. Flags alone do not establish item schema readiness.
- Filter work by closed-beta launch value. No broad architecture refactors, moves/renames, dependency or Gradle/Kotlin upgrades without an explicit task.
- Keep generated/local output separate; preserve fixtures, OCR snapshots, GOLD, datasets and diagnostic evidence.

## Receipt training

- `tools/receipt_training/` is development tooling; frozen OCR and explicit source identity are required.
- GOLD/evaluation must never enter production parser input. Do not inspect holdout details while tuning rules; follow the frozen development/holdout policy.
- Rules must generalize; never special-case receipt IDs. Keep training harness separate from runtime.

## Assistant

Calculations are deterministic over scoped persisted evidence. LLMs may interpret language or choose actual candidates; they may not invent totals, items or merchants. Preserve verification, provenance and partial-coverage semantics. Missing quantity never defaults to one; different units/currencies are not silently combined.

## Mobile

OCR stays local. Release API origin must be `https://api.qinndy.com`; retain the release-origin guard. Preserve ML Kit registrar constructor R8 rules and check final APK DEX. Never change the Android signing key. `receipt_items` is an Assistant tool value supported by the current Flutter DTO; old clients need separate compatibility consideration.

## Privacy-safe publication and tests

Runtime trust comes only from the pinned public semantic graph, never old private authority/corpus directories. Use `tools/authority_publication/README.md` for the explicit candidate-review/build boundary. Do not silently repin or expand approval. Legacy occurrence-only quantity authority is retired (UNKNOWN), not generalized. Historical compatibility must be exact; unsupported mappings are untrusted.
Ordinary tests are hermetic; historical private evaluation requires explicit `--private-corpus` and is excluded before collection. Never force-add local-only evidence. Inspect the staged index for privacy before baseline commits; local exclusions do not propagate to other clones. The local consolidation report is optional private working evidence.
