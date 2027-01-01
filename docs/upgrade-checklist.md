# OpenShift 4.22 → 5.0 upgrade checklist

OpenShift 5.0 (GA November 3, 2026, on Kubernetes 1.36) is an in-place
update from 4.22 — no reinstall, no cluster migration. Red Hat deliberately
split the work into two projects:

1. **The platform update** (this checklist, top half): 4.22 → 5.0.
2. **The RHCOS 10 node move** (bottom half): a separate project you schedule
   afterwards. Do not confuse the two — a cluster updated to 5.0 can stay on
   RHCOS 9.x for a while, but not forever (see the deadline below).

## Before the update

- [ ] Take an etcd backup and **verify it** (a backup you have not checked
      is a hope, not a backup).
- [ ] All cluster operators are **Available** and none are **Degraded**:
      `oc get clusteroperators` (`ocp5ready` flags a degraded,
      unavailable, or `Upgradeable=False` operator as a BLOCKER, and a
      `Progressing` one as a warning — let it settle first.)
- [ ] All machine config pools are **Updated** and none are degraded:
      `oc get machineconfigpools` (`ocp5ready` flags a degraded pool
      as a BLOCKER, and an updating, not-yet-updated, or paused pool
      as a warning.)
- [ ] All nodes are **Ready**, none are left cordoned, and none are
      under memory/disk/PID/network pressure:
      `oc get nodes` (`ocp5ready` flags a not-Ready node and a node
      under pressure — `MemoryPressure`, `DiskPressure`,
      `PIDPressure`, or `NetworkUnavailable` — as BLOCKERs, with the
      condition reason, and a cordoned node as a warning — the update
      drains and reboots nodes pool by pool, so an unhealthy node
      stalls its pool, a node under pressure is already evicting pods,
      and a cordoned one takes none of the rescheduled pods.)
- [ ] Run `ocp5ready` against the cluster (or `--live`) and **clear every
      BLOCKER** — in particular, uninstall the Node Observability Operator,
      which was removed in 5.0.
- [ ] Read the WARNINGs from the same run and decide, per item: fix now, or
      accept and schedule (DeploymentConfigs, ImageContentSourcePolicy,
      PolicyGenTemplates, and friends are deprecated in 5.0, not removed —
      they will not block this update).
- [ ] Check for **admin-ack gates**: some updates require an administrator
      acknowledgement before they proceed (`oc get clusterversion` and the
      update path in the console show them). Acknowledge deliberately, not
      by reflex. (`ocp5ready` flags `Upgradeable=False` from
      `oc get clusterversion -o yaml` as a BLOCKER, with the reason.)
- [ ] Check the **optional operators** you run (logging, GitOps, service
      mesh, virtualization, third-party): each one needs a version that
      supports 5.0, ideally updated or confirmed ready *before* the platform
      moves.
- [ ] Check the APIs your workloads use against the 5.0 release notes
      (`oc get apirequestcounts` shows APIs scheduled for removal).
      `ocp5ready` flags these from the same output: an API removed in
      5.0 is a BLOCKER, one removed in a later release is a warning.
- [ ] Confirm the update channel offers 5.0: you want **stable-5.0** for
      production. A channel pinned to 4.x (`stable-4.22`) never offers
      5.0 — `ocp5ready` warns on it from the same ClusterVersion input.
- [ ] Agree the maintenance window and the rollback reality: an in-place
      update can be paused and, in the early stages, backed out — plan who
      makes that call and on what evidence.

## The platform update

- [ ] Set the channel to **stable-5.0** and start the update to 5.0.
- [ ] Watch it progress: `oc get clusterversion --watch`, and keep an eye on
      cluster operators as they roll.
- [ ] Watch the machine config pools: nodes will reboot as pools update;
      confirm each pool returns to **Updated**.
- [ ] If the update stalls, read the operator that is Degraded first — the
      stall is almost always one operator explaining itself.

## After the update

- [ ] `oc get clusterversion` reports 5.0, Completed, with no errors.
- [ ] All cluster operators Available, none Degraded.
- [ ] All nodes Ready and on the expected version: `oc get nodes`.
- [ ] Run the health check again (openshift-doctor or your normal routine)
      and compare against the pre-update picture.
- [ ] Smoke-test the workloads that matter: routes/ingress answering,
      image pulls working, a VM up if you run OpenShift Virtualization.
- [ ] Confirm monitoring and alerting are green — an update that silently
      broke alerting is a debt you find out about later.

## Then: the RHCOS 10 project (separate, on its own schedule)

Updating to 5.0 does **not** move your nodes. New 5.0 installs default to
RHCOS 10.2; an updated cluster stays on RHCOS 9.x until you move it.
RHCOS 9.x is **deprecated in 5.0 and will be removed in 5.3** — so this
project has a deadline, but it is *your* schedule within that window.

- [ ] **Switch runC → crun first.** A node pool still on the runC runtime
      cannot move to RHCOS 10. (`ocp5ready` flags MachineConfigs that
      reference runC.) crun has been the default since 4.18, so most pools
      are already there.
- [ ] **Move iptables workloads to nftables or eBPF.** RHEL 10 does not ship
      iptables; anything that programs iptables rules itself (some network
      plugins, security agents, and home-grown DaemonSets) must move before
      its nodes switch. OpenShift has raised events for such pods since
      4.16 — go read them.
- [ ] **Move Helm v3 → Helm v4.** The Helm v3 CLI is deprecated in 5.0 and
      **gone in 5.1** — test your charts and pipelines with Helm v4 during
      the 5.0 window, not after it closes.
- [ ] Check node hardware against RHEL 10 requirements (for example,
      `x86-64-v2` CPUs are not compatible with RHCOS 10).
- [ ] **Move ALL nodes together.** Mixing RHCOS 9.x and 10.2 nodes in one
      cluster is not supported — this is a flag day per cluster, not a
      gradual rollout.
- [ ] Accept the one-way door: **there is no rollback from RHCOS 10 to
      RHCOS 9.** Pilot on a non-production cluster first, and have your
      application validation ready for the day.
- [ ] Put the date in the calendar now: **RHCOS 9.x is removed in
      OpenShift 5.3.** "Deprecated" is a warning; "removed" is a deadline.
