# qinndy current state

Local snapshot: 2026-10-15. No new production verification.

Receipt image → local Vision/ML Kit OCR → platform-neutral DTO → Linux parser/items → preview/confirm → persisted expense/evidence → deterministic Assistant. Server OCR remains disabled. One production env: `/etc/qinndy/.env`; code `/opt/qinndy`, data `/var/lib/qinndy`, origin `https://api.qinndy.com`. No production change in this transition.

Identity trust now uses a versioned public semantic publication with exact reviewed historical compatibility mappings. Private review/native corpus is outside runtime. Unsupported mappings are untrusted; persisted user rows are unchanged. Legacy occurrence-only quantity supplements deliberately become UNKNOWN/UNBOUND. Independently verified purchase units, current extraction, missing-quantity semantics and separate-unit aggregation remain intact.

Canonical Linux package: `deployment/linux/runtime_manifest.txt`. Public contract/build boundary: `tools/authority_publication/README.md`. Never deploy old private authority directories or historical corpus. A changed private bundle does not create runtime authority; explicit candidate review, immutable publication and pin change are required.

Private historical diagnostics/evaluation/experiments and legacy authority originals remain local-only. Ordinary tests use synthetic fixtures; explicit historical evaluation requires `--private-corpus` and is not part of normal collection. Training uses an explicit dataset root, frozen OCR/source identity and isolated GOLD/holdout policy. Do not retune parser rules on holdout or inject GOLD into parsing.

Production activation remains HOLD: verify installed schema/ledger/env/artifact/backup and fresh signed Android/iOS device smoke under a separate authorized task. Flags alone do not guarantee item schema readiness; the known unready-schema writer skip has not been changed. Desired DEFAULT_CURRENCY=EUR env delta is not applied. Existing backup runbook reports local encrypted restore; independent off-host drill remains deferred.

Root test APK remains ignored, retained and unsuitable as proof of a current beta build. Signing key/configuration unchanged. Release origin guard and ML Kit registrar keep rules stay required.

Start with AGENTS.md and status. Preserve dirty work. Run only targeted tests as Codex; the user reruns full Python/Flutter suites after this transition and reviews staging before committing. Private local consolidation report may be present under diagnostics/repo_consolidation. No commit, deploy, production migration/backfill or provider call was performed.
