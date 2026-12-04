# Changelog

## Unreleased

- New check: oc-mirror v1 config files (`ImageSetConfiguration` and
  `DeleteImageSetConfiguration` with `apiVersion
  mirror.openshift.io/v1alpha2`) are now flagged as a warning — the v1
  plugin is deprecated, and the file needs migrating to v2 (`v2alpha1`,
  no `storageConfig`). v2 files are clean. These are local files, not
  cluster resources, so the check runs on `--scan` and `--manifests`
  input.
- New examples: `examples/sample-imagesetconfig-v1.yaml` (flagged) and
  `examples/sample-imagesetconfig-v2.yaml` (the same config migrated to
  v2 — clean), showing the blocker and its fixed version side by side.

## 0.1.0 — 2026-11-29

- First release: OpenShift 5.0 readiness checks over saved `oc get ... -o yaml`
  output, arbitrary manifest files, a recursive `--scan` of a directory of
  YAML (for example a GitOps repo), or a live cluster via `--live`.
- BLOCKER check: the Node Observability Operator, which was removed in
  OpenShift 5.0 and must be uninstalled before updating.
- Warning checks: DeploymentConfig, ImageContentSourcePolicy,
  PolicyGenTemplate, and ClusterExtension `spec.serviceAccount` (all
  deprecated in 5.0); nodes still using the beta
  `failure-domain.beta.kubernetes.io` topology labels; nodes still on
  RHCOS 9.x (deprecated in 5.0, removed in 5.3); and MachineConfigs that
  reference the deprecated runC container runtime.
- Verdict line on every run: `OpenShift 5.0 readiness: READY`,
  `READY WITH WARNINGS`, or `NOT READY` (exit code 1 when a BLOCKER is found).
- Added `docs/upgrade-checklist.md` — the 4.22 → 5.0 upgrade checklist,
  including the separate RHCOS 10 node-move project that follows it.
- Added examples and unit tests covering every check.
