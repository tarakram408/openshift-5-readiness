# openshift-5-readiness

**Is this cluster — or this pile of manifests — ready for OpenShift 5.0?**

`ocp5ready` answers that one question in plain English. You feed it the same
YAML you would get from `oc get ... -o yaml`, or a whole GitOps repo, and it
flags the things that block or complicate the in-place update from
OpenShift 4.22 to 5.0 (GA November 3, 2026, on Kubernetes 1.36): the
operator that was *removed* in 5.0, the APIs and fields that were
*deprecated*, cluster operators and machine config pools that are not
settled, nodes that are not Ready, are left cordoned, or are under
memory/disk/PID/network pressure, nodes still on
RHCOS 9.x, and MachineConfigs still pinning the runC runtime.

Every finding is a `BLOCKER`, `WARN`, or `OK` line with a plain-English
explanation of what to do about it, followed by a summary and a one-line
verdict. It exits with code 1 when a BLOCKER is found, so it can also gate
a script or CI job, and with code 2 when the input itself cannot be
used (see "What the verdict means" below). It only flags what is actually in the input — it never
invents cluster state.

Planning the actual update? Start with the
[4.22 → 5.0 upgrade checklist](docs/upgrade-checklist.md) — including the
separate RHCOS 10 node move that follows it.

## Install

From source:

```bash
git clone https://github.com/tarakram408/openshift-5-readiness.git
cd openshift-5-readiness
pip install .
```

## Use

Against files you saved (works offline, no cluster needed):

```bash
oc get nodes -o yaml > nodes.yaml
oc get machineconfig -o yaml > machineconfigs.yaml
oc get subscription -A -o yaml > subscriptions.yaml
oc get deploymentconfig -A -o yaml > manifests.yaml
oc get apirequestcounts -o yaml > apirequestcounts.yaml
oc get clusterversion -o yaml > clusterversion.yaml
oc get clusteroperators -o yaml > clusteroperators.yaml
oc get machineconfigpools -o yaml > machineconfigpools.yaml

ocp5ready --nodes nodes.yaml --machineconfigs machineconfigs.yaml \
          --subscriptions subscriptions.yaml --manifests manifests.yaml \
          --manifests apirequestcounts.yaml --manifests clusterversion.yaml \
          --manifests clusteroperators.yaml \
          --manifests machineconfigpools.yaml
```

`--manifests` is repeatable and accepts any multi-document YAML — exported
resources, Helm output, a folder of files you care about.

Against a GitOps repo (recursively checks every `.yaml` / `.yml`):

```bash
ocp5ready --scan ./openshift-multicluster-gitops
```

Against a live cluster (`oc` must be installed and logged in):

```bash
ocp5ready --live
```

Try it on the bundled samples:

```bash
ocp5ready --nodes examples/sample-nodes.yaml \
          --manifests examples/sample-manifests.yaml \
          --manifests examples/sample-imagesetconfig-v1.yaml \
          --manifests examples/sample-apirequestcounts.yaml \
          --manifests examples/sample-clusterversion.yaml \
          --manifests examples/sample-clusteroperators.yaml \
          --manifests examples/sample-machineconfigpools.yaml \
          --subscriptions examples/sample-subscriptions.yaml \
          --machineconfigs examples/sample-machineconfig-runc.yaml
```

```
[BLOCKER] (nodes) Node node-3 is not Ready (Ready=False).
  Fix this node before updating to 5.0 — the update drains and reboots nodes pool by pool, and a node that is already unhealthy stalls its machine config pool and can strand its workloads. Reason: KubeletNotReady. PLEG is not healthy
[BLOCKER] (nodes) Node node-4 is under pressure: DiskPressure.
  DiskPressure=True (node disk space is low). Clear the pressure before updating to 5.0 — the kubelet is already evicting pods or cannot run them properly on this node, and the update asks the surviving nodes to absorb the pods rescheduled while each pool drains and reboots. Reason: KubeletHasDiskPressure. kubelet has disk pressure
[BLOCKER] (subscriptions) Node Observability Operator is still installed (openshift-operators/node-observability-operator).
  It was removed in OpenShift 5.0. Uninstall it before updating, or the update can fail.
[BLOCKER] (api-request-counts) API csistoragecapacities.v1beta1.storage.k8s.io is still in use and is removed in OpenShift 5.0.
  Calls to it will fail after the update — move the workloads calling it to the replacement API before updating. Seen from: csi-external-provisioner/v5.0.0.
[BLOCKER] (cluster-version) ClusterVersion reports Upgradeable=False — minor-version updates are blocked.
  The Cluster Version Operator will not allow the update to 5.0 until this is resolved. Read the condition, fix or acknowledge what it names, and confirm Upgradeable clears before updating. Reason: AdminAckRequired. Kubernetes 1.36 and therefore OpenShift 5.0 remove several APIs which require admin consideration. Evaluate workloads for removed APIs, then provide the administrator acknowledgement.
[BLOCKER] (cluster-operators) Cluster operator ingress is not healthy (Degraded=True, Available=False).
  Fix this operator before updating to 5.0 — part of its operand is non-functional and needs an administrator, and the update will not fix it. Reason: IngressDegraded. Some ingress pods are not ready. Reason: IngressUnavailable. The default ingress controller is not available.
[BLOCKER] (machine-config-pools) Machine config pool worker is degraded.
  At least one node failed to apply its machine config. Fix the degraded node(s) before updating to 5.0 — the update rolls new configs onto this pool. 1 node(s) are degraded. Reason: NodeDegraded. Node worker-3 failed to apply its config.
[WARN] (nodes) Node node-1 still uses the deprecated beta topology label(s): failure-domain.beta.kubernetes.io/zone.
  Switch to topology.kubernetes.io/zone and topology.kubernetes.io/region — anything selecting on the beta labels should be updated to match.
[WARN] (nodes) Node node-1 runs RHCOS 9.x (Red Hat Enterprise Linux CoreOS 9.6.20250804-0 (Plow)).
  RHCOS 9.x still works in OpenShift 5.0 but is deprecated and will be removed in 5.3. Plan the move to RHCOS 10.2 as its own project: all nodes must move together, mixing 9.x and 10.2 is not supported, and there is no rollback to 9.x.
[WARN] (nodes) Node node-3 is cordoned (spec.unschedulable).
  A cordoned node takes no new pods, so it does not take its share of the pods rescheduled while other nodes drain and reboot during the update. Uncordon it before updating, or make the cordon a deliberate part of the update plan.
[WARN] (machineconfigs) MachineConfig 99-worker-crio-runc references the runC container runtime.
  runC is deprecated in OpenShift 5.0, and a node pool still using it cannot move to RHCOS 10. Switch the container runtime to crun before moving nodes.
[WARN] (machineconfigs) MachineConfig 99-master-crio-runc references the runC container runtime.
  runC is deprecated in OpenShift 5.0, and a node pool still using it cannot move to RHCOS 10. Switch the container runtime to crun before moving nodes.
[WARN] (deploymentconfigs) DeploymentConfig prod/web is deprecated in OpenShift 5.0.
  Migrate it to a Deployment (apps/v1). DeploymentConfigs still work in 5.0, but they are on the removal path and new features land on Deployments.
[WARN] (image-content-source-policies) ImageContentSourcePolicy mirror-config is deprecated in OpenShift 5.0.
  Switch to ImageDigestMirrorSet and ImageTagMirrorSet, which replace it for configuring image mirrors.
[WARN] (policy-gen-templates) PolicyGenTemplate ztp-policies/common-policies is deprecated in OpenShift 5.0.
  Move to PolicyGenerator resources (policy.open-cluster-management.io/v1) to generate your ACM policies.
[WARN] (cluster-extensions) ClusterExtension gitops-extension sets spec.serviceAccount.
  OLM v1 ignores that field in OpenShift 5.0, so the extension may run with a different identity than you expect. Remove the field and configure the service account the OLM v1 way.
[WARN] (oc-mirror-v1) oc-mirror v1 config ImageSetConfiguration mirror-config (apiVersion mirror.openshift.io/v1alpha2).
  The oc-mirror v1 plugin is deprecated. Migrate this file to v2 before relying on it again: change apiVersion to mirror.openshift.io/v2alpha1, remove storageConfig, and use explicit registry hostnames in additionalImages. Run it with `oc mirror --v2` afterwards.
[WARN] (api-request-counts) API flowschemas.v1beta2.flowcontrol.apiserver.k8s.io is still in use and is removed in release 1.38.
  It still works in 5.0, but the move has a deadline — migrate the workloads calling it. Seen from: kube-controller-manager/v1.36.0.
[WARN] (cluster-version) Update channel is stable-4.22, pinned to a 4.x minor.
  That channel will never offer OpenShift 5.0. Switch to stable-5.0 when you are ready to take the update.
[WARN] (cluster-operators) Cluster operator monitoring reports Progressing=True — it is mid-rollout.
  Let it settle to Available and not Progressing before starting the 5.0 update. Reason: RollingOut. Rolling out the new prometheus image.
[WARN] (machine-config-pools) Machine config pool master is still Updating.
  The pool is mid-rollout and its nodes are rebooting. Wait for it to report Updated before starting the 5.0 update.
[OK] (nodes) Node node-2 runs RHCOS 10.x — the current node OS for OpenShift 5.0.
  No node-OS action needed for this node.

Summary: 7 blocker(s), 14 warning(s), 1 OK.
OpenShift 5.0 readiness: NOT READY
```

## What it checks

| Check | Severity | What to do |
|---|---|---|
| Node Observability Operator still installed (a `Subscription` for `node-observability-operator`) | BLOCKER | It was **removed** in 5.0 — uninstall it before updating. |
| API still in use that is removed in 5.0 or earlier (an `APIRequestCount` with `status.removedInRelease` of `1.36`/`5.0` or anything before them, e.g. `1.32` or `4.22` in a saved file) | BLOCKER | Calls to it fail after the update — move the workload to the replacement API first. The finding names the `userAgent`(s) calling it. |
| `ClusterVersion` with `Upgradeable=False` or `Failing=True` | BLOCKER | The cluster's own update gate is closed — resolve or acknowledge what the condition message names (often the removed-API admin ack) before updating. |
| `ClusterVersion` `Progressing=True`, `RetrievedUpdates=False`, or a channel pinned to 4.x (`stable-4.22`) | WARN | Let the in-flight update finish / fix update retrieval / switch to `stable-5.0` — a 4.x channel never offers 5.0. |
| `ClusterOperator` with `Degraded=True`, `Available=False`, or `Upgradeable=False` | BLOCKER | The operator is not healthy, or says it is not safe to update — fix it before updating; the update will not fix it for you. |
| `ClusterOperator` with `Progressing=True` | WARN | Mid-rollout — let it settle before starting the update. Healthy operators produce no finding. |
| `MachineConfigPool` degraded (`Degraded=True` or `degradedMachineCount` above 0) | BLOCKER | A node failed to apply its config — fix it before the update rolls new configs onto the pool. |
| `MachineConfigPool` `Updating=True`, not `Updated`, or paused (`spec.paused`) | WARN | Wait for the pool to settle; a paused pool does not roll out config changes, so unpause it or schedule the unpause. |
| Node not Ready (`Ready=False` or `Ready=Unknown`) | BLOCKER | The update drains and reboots nodes pool by pool — an unhealthy node stalls its pool and can strand its workloads. The finding carries the condition reason/message. A node with no Ready condition is not flagged. |
| Node under pressure (`MemoryPressure`, `DiskPressure`, `PIDPressure`, or `NetworkUnavailable` = `True`) | BLOCKER | Even a Ready node under pressure is already evicting pods or cannot run them properly, and the surviving nodes must absorb rescheduled pods while each pool drains — clear the pressure first. Several pressure conditions on one node collapse into one finding; `False`/`Unknown`/missing are not flagged. |
| Node cordoned (`spec.unschedulable`) | WARN | It takes no new pods, so it does not share the pods rescheduled while other nodes drain — uncordon it, or make the cordon deliberate. |
| API still in use that is removed in a later release (`status.removedInRelease` after `1.36`/`5.0`, e.g. `1.38` or `5.1`) | WARN | Still works in 5.0, but the move has a deadline — migrate the calling workloads. An entry with no recorded requests (`requestCount` 0) is not flagged. |
| `DeploymentConfig` | WARN | Deprecated in 5.0 — migrate to a `Deployment`. |
| `ImageContentSourcePolicy` | WARN | Deprecated in 5.0 — switch to `ImageDigestMirrorSet` / `ImageTagMirrorSet`. |
| `PolicyGenTemplate` | WARN | Deprecated in 5.0 — move to `PolicyGenerator`. |
| `ClusterExtension` with `spec.serviceAccount` | WARN | OLM v1 ignores the field in 5.0 — remove it. |
| Node with `failure-domain.beta.kubernetes.io/zone` or `/region` labels | WARN | Deprecated — use `topology.kubernetes.io/zone` and `/region`. |
| Node on RHCOS 9.x | WARN | Deprecated in 5.0, removed in 5.3 — plan the move to RHCOS 10.2 (all nodes together, no mixing, no rollback). |
| `MachineConfig` referencing the runC runtime | WARN | runC is deprecated and blocks the RHCOS 10 move — switch to crun. Base64-encoded file contents (the `contents.source` data URIs a real cluster carries) are decoded before searching, and only `MachineConfig` documents are checked, so a ConfigMap merely mentioning runC in a scanned repo is not flagged. (`crun` itself is never flagged.) |
| oc-mirror v1 config file (`ImageSetConfiguration` / `DeleteImageSetConfiguration` with `apiVersion mirror.openshift.io/v1alpha2`) | WARN | Deprecated — migrate the file to v2 (`v2alpha1`, drop `storageConfig`). Caught from `--scan` / `--manifests` input, since these are local files, not cluster resources. |
| Node on RHCOS 10.x | OK | Nothing to do on the node-OS front. |

Not auto-detectable, so they live in the
[upgrade checklist](docs/upgrade-checklist.md) instead: moving iptables
workloads to nftables/eBPF before RHCOS 10, Helm v3 → v4 before 5.1,
and SQLite-based operator catalogs → file-based catalogs.

## What the verdict means

| Verdict | Exit code | Meaning |
|---|---|---|
| `READY` | 0 | Nothing in the input blocks or complicates the update. |
| `READY WITH WARNINGS` | 0 | No BLOCKERs, but deprecated things are present — they still work in 5.0, so decide per item: fix now, or accept and schedule. |
| `NOT READY` | 1 | At least one BLOCKER — fix those before updating. The non-zero exit code lets a script or CI job gate on it. |
| *(no verdict)* | 2 | The input itself could not be used — a missing file, malformed YAML, an empty file, or plain `oc get` table output instead of `-o yaml`. The error names the flag and file and says how to regenerate it; it never reports `READY` over input it could not read. |

## FAQ

**Does `READY` mean my cluster is ready?**
It means nothing *in the input you gave it* is flagged. The tool only
checks what is actually in the files, scan, or live fetch — it never
invents cluster state. Feed it more of the cluster (or use `--live`)
for a fuller picture, and still work the
[upgrade checklist](docs/upgrade-checklist.md) for the parts no YAML
can show.

**Why did `--scan` skip a file?**
A GitOps repo often holds Helm templates and other files that are not
plain YAML. `--scan` skips anything it cannot parse, prints a
`WARN: skipped a file during --scan: ...` line naming each one, and
checks everything else. Read those lines — a skipped file was not
checked. Empty files in a scan are ignored silently.

**I saved `oc get nodes` output and got an error.**
That is the plain table, not YAML. Regenerate it with `-o yaml`:
`oc get nodes -o yaml > nodes.yaml`.

**Do warnings block the update?**
No. A `WARN` is deprecated in 5.0, not removed — it still works after
the update. Only a `BLOCKER` (exit code 1) says fix this first.

## Development

```bash
pip install -e .
python -m pytest tests/
```

The checks themselves are pure functions over parsed YAML, so every rule is
unit-tested offline in `tests/`. Contributions welcome — new
checks are just a function that takes parsed documents and returns
`Finding` objects.

## Part of a small family

- [openshift-doctor](https://github.com/tarakram408/openshift-doctor) —
  plain-English *health* checks for a running OpenShift/Kubernetes cluster.
  This tool is its sibling: doctor asks "is it healthy?", this one asks
  "is it ready for 5.0?"
- [sre-skills](https://github.com/tarakram408/claude-sre-skills) — Agent Skills for
  SRE and platform work, including an upgrade-readiness workflow that can
  drive this checker.

## License

MIT — see [LICENSE](LICENSE).
