# Changelog

## 0.8.0 — 2027-01-01

- New check: nodes under pressure, from the same `oc get nodes -o yaml`
  input (also `--live`, `--manifests`, and `--scan`). A node reporting
  `MemoryPressure`, `DiskPressure`, `PIDPressure`, or
  `NetworkUnavailable` as True is a BLOCKER, even when it is still
  Ready — the kubelet is already evicting pods or cannot run them
  properly, and the update asks the surviving nodes to absorb the
  pods rescheduled while each pool drains and reboots. Several
  pressure conditions on one node collapse into one finding, with the
  condition reasons/messages; False/Unknown/missing pressure
  conditions are not flagged. + 6 tests (84 → 90, all passing), and
  `examples/sample-nodes.yaml` now also carries `node-4`, Ready but
  under disk pressure (bundled-sample output is now 7 blockers /
  14 warnings / 1 OK).
- Correctness fixes, found by re-reading the checks against real
  cluster output. The runC check now decodes base64 `contents.source`
  data URIs before searching — that is how `oc get machineconfig`
  actually carries file contents, so a pool pinned to runC was
  previously invisible unless the contents were shown decoded — and
  it only checks `MachineConfig` documents, so a ConfigMap or runbook
  merely mentioning runC in a scanned repo is no longer flagged as a
  node config. The removed-API check now treats a
  `removedInRelease` earlier than 5.0 / Kubernetes 1.36 (`1.32`,
  `4.22`, ...) as the BLOCKER it is, instead of a warning claiming it
  still works in 5.0; later releases (`1.38`, `5.1`) still warn.
  + 7 tests (77 → 84, all passing), and
  `examples/sample-machineconfig-runc.yaml` now also carries the
  base64-encoded form.

## 0.7.0 — 2026-12-24

- Plain-English input errors, exit code 2: a missing file, malformed
  YAML (with line/column), an empty file, or plain `oc get` table
  output instead of `-o yaml` now produces an error naming the flag
  and file and how to regenerate it, instead of a traceback — or,
  worse, a silent `READY` over input that was never really read.
  `--scan` skips files it cannot parse (Helm templates in a GitOps
  repo, say), prints a warning naming each skipped file, and still
  checks everything else; a `--scan` directory that does not exist is
  an error. New `tests/test_cli.py` covers these cases plus
  multi-document files and the BLOCKER exit code (68 → 77 tests).
- README: new "What the verdict means" section (verdicts and exit
  codes 0/1/2) and an FAQ — what `READY` does and does not promise,
  why `--scan` skips files, and whether warnings block the update.

## 0.6.0 — 2026-12-20

- New check: node update readiness, from `oc get nodes -o yaml` (also
  fetched by `--live`, and now also run over `--manifests`/`--scan`
  input). A node that is not Ready (`Ready=False`, or `Ready=Unknown`
  when the kubelet has stopped reporting) is a BLOCKER, with the
  condition reason/message — the update drains and reboots nodes pool
  by pool, and an unhealthy node stalls its machine config pool. A
  cordoned node (`spec.unschedulable`) is a warning: it takes no new
  pods, so uncordon it before updating or make the cordon deliberate.
  A node with no Ready condition is not flagged.
- New example node: `examples/sample-nodes.yaml` now also carries
  `node-3`, not Ready (`KubeletNotReady`) and cordoned.

## 0.5.0 — 2026-12-16

- New checks: cluster operators and machine config pools that are not
  settled, from `oc get clusteroperators -o yaml` and
  `oc get machineconfigpools -o yaml` (both also fetched by `--live`).
  A `ClusterOperator` with `Degraded=True`, `Available=False`, or
  `Upgradeable=False` is a BLOCKER; `Progressing=True` is a warning,
  and healthy operators produce no finding. A `MachineConfigPool`
  that is degraded (`Degraded=True` or a non-zero
  `degradedMachineCount`) is a BLOCKER; a pool still `Updating`, not
  `Updated`, or paused (`spec.paused` — it does not roll out config
  changes) is a warning.
- New examples: `examples/sample-clusteroperators.yaml` (degraded
  ingress, progressing monitoring, healthy authentication) and
  `examples/sample-machineconfigpools.yaml` (degraded worker pool,
  updating master pool).

## 0.4.0 — 2026-12-12

- New check: the cluster's own update gates, from
  `oc get clusterversion -o yaml`. `Upgradeable=False` and
  `Failing=True` are BLOCKERs — the Cluster Version Operator will not
  allow (or the cluster cannot safely take) the minor-version update
  until the condition's reason/message is resolved, commonly the
  administrator acknowledgement that removed APIs were checked.
  `Progressing=True` (an update is already in flight),
  `RetrievedUpdates=False` (available updates could not be retrieved),
  and an update channel pinned to a 4.x minor (`stable-4.22` and
  friends — it will never offer 5.0; switch to `stable-5.0`) are
  warnings. Missing/`Unknown` conditions are not flagged. Also fetched
  by `--live`.
- New example: `examples/sample-clusterversion.yaml` — a cluster with
  `Upgradeable=False` (`AdminAckRequired`) on the `stable-4.22`
  channel.
- Fixed the indentation of the `apirequestcounts` entry in the
  `--live` fetch list in `cli.py`.

## 0.3.0 — 2026-12-08

- New check: APIs still in use that are scheduled for removal
  (`APIRequestCount` resources from `oc get apirequestcounts -o yaml`).
  An API whose `status.removedInRelease` is `1.36` (the Kubernetes
  version OpenShift 5.0 runs on) or `5.0` is a BLOCKER — calls to it
  fail after the update. One removed in a later release is a warning.
  Entries with no recorded requests (`requestCount` 0) are not flagged,
  and the finding names the top `userAgent`(s) calling the API so the
  workload can be found. Also fetched by `--live`.
- New example: `examples/sample-apirequestcounts.yaml` — one BLOCKER
  (CSIStorageCapacity v1beta1, removed in Kubernetes 1.36), one WARN
  (FlowSchema v1beta2, removed in 1.38), and two clean entries.

## 0.2.0 — 2026-12-04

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
