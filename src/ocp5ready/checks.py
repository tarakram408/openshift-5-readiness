"""OpenShift 5.0 readiness checks that run on parsed YAML documents.

Each check takes plain Python data (already parsed from YAML) and returns a
list of Finding objects. No cluster access happens here, which keeps every
check unit-testable offline.

A check only flags what is actually present in the input. If a resource is
not in the input, it is not mentioned — nothing about the cluster is assumed.

Severities:
  BLOCKER — will break or block the update to 5.0; fix before updating.
  WARN    — deprecated in 5.0; still works, but plan the move.
  OK      — checked and fine.
"""

import base64
import binascii
import re

import yaml
from dataclasses import dataclass

BLOCKER = "BLOCKER"
WARN = "WARN"
OK = "OK"


@dataclass
class Finding:
    severity: str  # "BLOCKER", "WARN", or "OK"
    check: str
    title: str
    detail: str


def _iter_docs(docs):
    """Yield individual resource documents from any parsed YAML input.

    Accepts None, a single document, a list of documents, or a
    `kind: List` document (as produced by `oc get ... -o yaml`).
    """
    if docs is None:
        return
    if isinstance(docs, dict):
        if isinstance(docs.get("items"), list):
            for item in docs["items"]:
                yield from _iter_docs(item)
        else:
            yield docs
    elif isinstance(docs, (list, tuple)):
        for doc in docs:
            yield from _iter_docs(doc)


def _name(doc):
    meta = doc.get("metadata", {}) or {}
    name = meta.get("name", "<unknown>")
    namespace = meta.get("namespace")
    return f"{namespace}/{name}" if namespace else name


def check_deploymentconfigs(docs):
    """DeploymentConfig is deprecated in 5.0; migrate to Deployment."""
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") == "DeploymentConfig":
            findings.append(
                Finding(
                    WARN,
                    "deploymentconfigs",
                    f"DeploymentConfig {_name(doc)} is deprecated in OpenShift 5.0.",
                    "Migrate it to a Deployment (apps/v1). DeploymentConfigs still "
                    "work in 5.0, but they are on the removal path and new features "
                    "land on Deployments.",
                )
            )
    return findings


def check_image_content_source_policies(docs):
    """ImageContentSourcePolicy is deprecated in 5.0."""
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") == "ImageContentSourcePolicy":
            findings.append(
                Finding(
                    WARN,
                    "image-content-source-policies",
                    f"ImageContentSourcePolicy {_name(doc)} is deprecated in "
                    "OpenShift 5.0.",
                    "Switch to ImageDigestMirrorSet and ImageTagMirrorSet, which "
                    "replace it for configuring image mirrors.",
                )
            )
    return findings


def check_policy_gen_templates(docs):
    """PolicyGenTemplate is deprecated in 5.0; use PolicyGenerator."""
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") == "PolicyGenTemplate":
            findings.append(
                Finding(
                    WARN,
                    "policy-gen-templates",
                    f"PolicyGenTemplate {_name(doc)} is deprecated in OpenShift 5.0.",
                    "Move to PolicyGenerator resources "
                    "(policy.open-cluster-management.io/v1) to generate your "
                    "ACM policies.",
                )
            )
    return findings


def check_cluster_extensions(docs):
    """OLM v1 ignores spec.serviceAccount on a ClusterExtension in 5.0."""
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "ClusterExtension":
            continue
        spec = doc.get("spec", {}) or {}
        if "serviceAccount" in spec:
            findings.append(
                Finding(
                    WARN,
                    "cluster-extensions",
                    f"ClusterExtension {_name(doc)} sets spec.serviceAccount.",
                    "OLM v1 ignores that field in OpenShift 5.0, so the extension "
                    "may run with a different identity than you expect. Remove "
                    "the field and configure the service account the OLM v1 way.",
                )
            )
    return findings


def check_subscriptions(docs):
    """The Node Observability Operator was removed in 5.0 — a BLOCKER."""
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "Subscription":
            continue
        package = (doc.get("spec", {}) or {}).get("name", "")
        if package == "node-observability-operator":
            findings.append(
                Finding(
                    BLOCKER,
                    "subscriptions",
                    f"Node Observability Operator is still installed "
                    f"({_name(doc)}).",
                    "It was removed in OpenShift 5.0. Uninstall it before "
                    "updating, or the update can fail.",
                )
            )
    return findings


def _condition(doc, cond_type):
    """The status.conditions entry of the given type, or None."""
    for cond in (doc.get("status", {}) or {}).get("conditions") or []:
        if isinstance(cond, dict) and cond.get("type") == cond_type:
            return cond
    return None


def _condition_note(cond):
    """Reason + message from a condition, collapsed to one line."""
    parts = []
    if cond.get("reason"):
        parts.append(f"Reason: {cond['reason']}.")
    if cond.get("message"):
        parts.append(" ".join(str(cond["message"]).split()))
    return " ".join(parts)


_BETA_ZONE = "failure-domain.beta.kubernetes.io/zone"
_BETA_REGION = "failure-domain.beta.kubernetes.io/region"
_COREOS_RE = re.compile(r"CoreOS\s+(\d+)")

# Node conditions that mean the kubelet is already struggling, with the
# plain-English reading of each. True is the bad value for all of them
# (unlike Ready, where True is good).
_PRESSURE_CONDITIONS = {
    "MemoryPressure": "node memory is low",
    "DiskPressure": "node disk space is low",
    "PIDPressure": "too many processes are running on the node",
    "NetworkUnavailable": "the node's network is not correctly configured",
}


def check_nodes(nodes):
    """Per node: update readiness, beta topology labels, RHCOS 9.x.

    A node that is not Ready (``Ready=False`` or ``Ready=Unknown`` — the
    kubelet has stopped reporting) is a BLOCKER: the update drains and
    reboots nodes pool by pool, and a node that is already unhealthy
    stalls its machine config pool and can strand the workloads that
    were on it. A cordoned node (``spec.unschedulable``) is a warning —
    cordoning is often deliberate maintenance, but a node left cordoned
    through the update does not take its share of rescheduled pods, so
    uncordon it or make the cordon a deliberate part of the plan. A node
    with no Ready condition at all (a manifest template, say) is not
    flagged: nothing about its health is assumed.

    A node reporting a pressure condition (``MemoryPressure``,
    ``DiskPressure``, ``PIDPressure``, or ``NetworkUnavailable`` set to
    True) is also a BLOCKER, even when it is still Ready: the kubelet
    is already evicting pods or cannot run them properly, and the
    update then asks the surviving nodes to absorb the pods rescheduled
    while each pool drains and reboots. Several pressure conditions on
    one node collapse into one finding. False/Unknown/missing pressure
    conditions are not flagged.
    """
    findings = []
    for node in _iter_docs(nodes):
        if node.get("kind") not in (None, "Node"):
            continue
        meta = node.get("metadata", {}) or {}
        name = meta.get("name", "<unknown>")
        ready = _condition(node, "Ready")
        if ready is not None and str(ready.get("status")) in ("False", "Unknown"):
            note = _condition_note(ready)
            findings.append(
                Finding(
                    BLOCKER,
                    "nodes",
                    f"Node {name} is not Ready (Ready={ready.get('status')}).",
                    "Fix this node before updating to 5.0 — the update "
                    "drains and reboots nodes pool by pool, and a node "
                    "that is already unhealthy stalls its machine config "
                    "pool and can strand its workloads."
                    + (f" {note}" if note else ""),
                )
            )
        pressures = [
            (cond_type, _condition(node, cond_type))
            for cond_type in _PRESSURE_CONDITIONS
        ]
        pressures = [
            (cond_type, cond)
            for cond_type, cond in pressures
            if cond is not None and str(cond.get("status")) == "True"
        ]
        if pressures:
            readings = "; ".join(
                f"{cond_type}=True ({_PRESSURE_CONDITIONS[cond_type]})"
                for cond_type, _cond in pressures
            )
            notes = " ".join(
                note
                for note in (_condition_note(cond) for _type, cond in pressures)
                if note
            )
            findings.append(
                Finding(
                    BLOCKER,
                    "nodes",
                    f"Node {name} is under pressure: "
                    f"{', '.join(cond_type for cond_type, _cond in pressures)}.",
                    f"{readings}. Clear the pressure before updating to "
                    "5.0 — the kubelet is already evicting pods or cannot "
                    "run them properly on this node, and the update asks "
                    "the surviving nodes to absorb the pods rescheduled "
                    "while each pool drains and reboots."
                    + (f" {notes}" if notes else ""),
                )
            )
        if (node.get("spec", {}) or {}).get("unschedulable"):
            findings.append(
                Finding(
                    WARN,
                    "nodes",
                    f"Node {name} is cordoned (spec.unschedulable).",
                    "A cordoned node takes no new pods, so it does not "
                    "take its share of the pods rescheduled while other "
                    "nodes drain and reboot during the update. Uncordon "
                    "it before updating, or make the cordon a deliberate "
                    "part of the update plan.",
                )
            )
        labels = meta.get("labels", {}) or {}
        beta = [key for key in (_BETA_ZONE, _BETA_REGION) if key in labels]
        if beta:
            findings.append(
                Finding(
                    WARN,
                    "nodes",
                    f"Node {name} still uses the deprecated beta topology "
                    f"label(s): {', '.join(beta)}.",
                    "Switch to topology.kubernetes.io/zone and "
                    "topology.kubernetes.io/region — anything selecting on the "
                    "beta labels should be updated to match.",
                )
            )
        node_info = (node.get("status", {}) or {}).get("nodeInfo", {}) or {}
        os_image = node_info.get("osImage", "") or ""
        match = _COREOS_RE.search(os_image)
        if match:
            major = int(match.group(1))
            if major <= 9:
                findings.append(
                    Finding(
                        WARN,
                        "nodes",
                        f"Node {name} runs RHCOS {major}.x ({os_image}).",
                        "RHCOS 9.x still works in OpenShift 5.0 but is "
                        "deprecated and will be removed in 5.3. Plan the move "
                        "to RHCOS 10.2 as its own project: all nodes must move "
                        "together, mixing 9.x and 10.2 is not supported, and "
                        "there is no rollback to 9.x.",
                    )
                )
            else:
                findings.append(
                    Finding(
                        OK,
                        "nodes",
                        f"Node {name} runs RHCOS {major}.x — the current node "
                        "OS for OpenShift 5.0.",
                        "No node-OS action needed for this node.",
                    )
                )
    return findings


_RUNC_RE = re.compile(r"\brunc\b", re.IGNORECASE)
_DATA_URI_B64_RE = re.compile(r"data:[^,\s]*;base64,([A-Za-z0-9+/=_-]+)")


def _decoded_data_uris(value):
    """Decoded text of every base64 data URI found in a parsed document.

    On a real cluster, `oc get machineconfig -o yaml` carries file
    contents as Ignition `contents.source` data URIs —
    `data:text/plain;charset=utf-8;base64,...` — so the plain text of
    the document never contains the file's actual contents. Decoding
    those URIs is what lets a text search see inside the files.
    Anything that does not decode cleanly is skipped, never an error.
    """
    texts = []
    if isinstance(value, dict):
        for item in value.values():
            texts += _decoded_data_uris(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            texts += _decoded_data_uris(item)
    elif isinstance(value, str):
        for match in _DATA_URI_B64_RE.finditer(value):
            try:
                decoded = base64.b64decode(match.group(1), validate=False)
            except (binascii.Error, ValueError):
                continue
            texts.append(decoded.decode("utf-8", errors="ignore"))
    return texts


def check_machineconfigs(docs):
    """A MachineConfig that pins the runC runtime blocks the RHCOS 10 move.

    The whole document is searched as text, because the runtime can be set
    in several places (a CRI-O drop-in file, a kubelet config, ...), and
    base64 data-URI file contents are decoded and searched too, because
    that is how a real cluster carries them. The word-boundary match
    deliberately does not fire on "crun". Only MachineConfig documents
    are checked: in a scanned repo, a ConfigMap or runbook that merely
    mentions runC is not a node config pinning it.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") not in (None, "MachineConfig"):
            continue
        text = yaml.safe_dump(doc) + "\n" + "\n".join(_decoded_data_uris(doc))
        if _RUNC_RE.search(text):
            findings.append(
                Finding(
                    WARN,
                    "machineconfigs",
                    f"MachineConfig {_name(doc)} references the runC "
                    "container runtime.",
                    "runC is deprecated in OpenShift 5.0, and a node pool "
                    "still using it cannot move to RHCOS 10. Switch the "
                    "container runtime to crun before moving nodes.",
                )
            )
    return findings


_OC_MIRROR_V1_API = "mirror.openshift.io/v1alpha2"
_OC_MIRROR_V2_API = "mirror.openshift.io/v2alpha1"
_OC_MIRROR_KINDS = ("ImageSetConfiguration", "DeleteImageSetConfiguration")


def check_oc_mirror_v1(docs):
    """An oc-mirror v1 config file (ImageSetConfiguration v1alpha2).

    The oc-mirror v1 plugin is deprecated: its config format is
    `mirror.openshift.io/v1alpha2`, while v2 uses `v2alpha1` and drops
    `storageConfig`. A v1 file still runs today (with `--v1`), but it is
    on the removal path — migrate the file to v2 before the 5.0 update
    window closes, so the next mirror run does not fail. These are local
    files, not cluster resources, so this check fires on `--scan` and
    `--manifests` input, where a GitOps repo or mirror workspace lives.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") not in _OC_MIRROR_KINDS:
            continue
        api_version = doc.get("apiVersion", "")
        if api_version != _OC_MIRROR_V1_API:
            continue
        name = (doc.get("metadata", {}) or {}).get("name") or "<unnamed>"
        findings.append(
            Finding(
                WARN,
                "oc-mirror-v1",
                f"oc-mirror v1 config {doc['kind']} {name} "
                f"(apiVersion {_OC_MIRROR_V1_API}).",
                "The oc-mirror v1 plugin is deprecated. Migrate this file "
                "to v2 before relying on it again: change apiVersion to "
                f"{_OC_MIRROR_V2_API}, remove storageConfig, and use "
                "explicit registry hostnames in additionalImages. Run it "
                "with `oc mirror --v2` afterwards.",
            )
        )
    return findings


# OpenShift 5.0 runs Kubernetes 1.36, so an API removed in Kubernetes 1.36
# is gone in 5.0; an OCP-style "5.0" value means the same thing. An API
# removed in an *earlier* release (1.32, 4.22, ...) is just as gone — a
# saved file or scanned repo can still carry such an entry, and calling
# it a warning that "still works in 5.0" would be plain wrong.
_REMOVED_IN_5_0 = ("5.0", "1.36")
_RELEASE_RE = re.compile(r"^(\d+)\.(\d+)(?:\.\d+)?$")


def _removed_by_5_0(removed):
    """True if a removedInRelease value is 5.0 / Kubernetes 1.36 or earlier.

    Kubernetes-style values (1.x) compare against 1.36, OpenShift-style
    values (4.x, 5.x) against 5.0. Anything unparseable, or in a scheme
    this tool does not know, is not assumed to block.
    """
    match = _RELEASE_RE.match(removed)
    if not match:
        return removed in _REMOVED_IN_5_0
    major, minor = int(match.group(1)), int(match.group(2))
    if major == 1:
        return minor <= 36
    if major in (4, 5):
        return (major, minor) <= (5, 0)
    return False


def _top_user_agents(status, limit=3):
    """Distinct userAgents calling this API, from status.last24h.

    Names the workload behind the requests, so the fix has an owner.
    Returns at most `limit` agents, in first-seen order.
    """
    agents = []
    for hour in status.get("last24h") or []:
        for user in (hour or {}).get("byUser") or []:
            agent = (user or {}).get("userAgent")
            if agent and agent not in agents:
                agents.append(agent)
                if len(agents) >= limit:
                    return agents
    return agents


def check_api_request_counts(docs):
    """An API still in use that is scheduled for removal (APIRequestCount).

    `oc get apirequestcounts` tracks which APIs workloads still call and
    the release each one is removed in (status.removedInRelease). An API
    removed in 5.0 — Kubernetes 1.36, or an OCP-style "5.0" — or in any
    earlier release is a BLOCKER: calls to it fail after the update (or
    already do). One removed in a later release is a WARN: it still
    works in 5.0, but the move has a deadline. An entry with no recorded
    requests (requestCount 0) is not flagged — nothing uses it, so there
    is nothing to fix.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "APIRequestCount":
            continue
        status = doc.get("status", {}) or {}
        removed = str(status.get("removedInRelease") or "").strip()
        if not removed:
            continue
        count = status.get("requestCount")
        if isinstance(count, (int, float)) and count <= 0:
            continue
        name = (doc.get("metadata", {}) or {}).get("name", "<unknown>")
        agents = _top_user_agents(status)
        agent_note = f" Seen from: {', '.join(agents)}." if agents else ""
        if _removed_by_5_0(removed):
            if removed in _REMOVED_IN_5_0:
                title = (
                    f"API {name} is still in use and is removed in "
                    "OpenShift 5.0."
                )
            else:
                title = (
                    f"API {name} is still in use and was removed in "
                    f"release {removed}, before OpenShift 5.0."
                )
            findings.append(
                Finding(
                    BLOCKER,
                    "api-request-counts",
                    title,
                    "Calls to it will fail after the update — move the "
                    "workloads calling it to the replacement API before "
                    f"updating.{agent_note}",
                )
            )
        else:
            findings.append(
                Finding(
                    WARN,
                    "api-request-counts",
                    f"API {name} is still in use and is removed in "
                    f"release {removed}.",
                    "It still works in 5.0, but the move has a deadline — "
                    f"migrate the workloads calling it.{agent_note}",
                )
            )
    return findings


# A channel pinned to a 4.x minor (stable-4.22, fast-4.21, eus-4.20, ...)
# will never offer the 5.0 update; the channel has to move first.
_CHANNEL_4X_RE = re.compile(r"-4\.\d+$")


def check_cluster_version(docs):
    """The cluster's own update gates, from `oc get clusterversion -o yaml`.

    The ClusterVersion resource is where OpenShift itself says whether an
    update may proceed:
      - Upgradeable=False is a BLOCKER: the Cluster Version Operator
        prevents minor-version updates (4.22 -> 5.0 included) until the
        reason in the condition message is dealt with — commonly an
        administrator acknowledgement that removed APIs were checked.
      - Failing=True is a BLOCKER: the cluster cannot reach its desired
        state and needs an administrator before any update.
      - Progressing=True is a WARN: an update is already in flight; let
        it finish (or fail) before planning the next one.
      - RetrievedUpdates=False is a WARN: available updates could not be
        retrieved, so the 5.0 update may not even be visible yet.
      - A channel pinned to 4.x (stable-4.22 and friends) is a WARN: it
        will never offer 5.0 — switch to stable-5.0 when ready.
    Missing conditions are not flagged: absent/Unknown Upgradeable means
    updates are allowed, and nothing is assumed beyond the input.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "ClusterVersion":
            continue
        upgradeable = _condition(doc, "Upgradeable")
        if upgradeable and str(upgradeable.get("status")) == "False":
            note = _condition_note(upgradeable)
            findings.append(
                Finding(
                    BLOCKER,
                    "cluster-version",
                    "ClusterVersion reports Upgradeable=False — minor-version "
                    "updates are blocked.",
                    "The Cluster Version Operator will not allow the update "
                    "to 5.0 until this is resolved. Read the condition, fix "
                    "or acknowledge what it names, and confirm Upgradeable "
                    f"clears before updating. {note}".strip(),
                )
            )
        failing = _condition(doc, "Failing")
        if failing and str(failing.get("status")) == "True":
            note = _condition_note(failing)
            findings.append(
                Finding(
                    BLOCKER,
                    "cluster-version",
                    "ClusterVersion reports Failing=True — the cluster cannot "
                    "reach its desired state.",
                    "Fix the failing condition first; starting the 5.0 "
                    f"update on an unhealthy cluster compounds the problem. {note}".strip(),
                )
            )
        progressing = _condition(doc, "Progressing")
        if progressing and str(progressing.get("status")) == "True":
            note = _condition_note(progressing)
            findings.append(
                Finding(
                    WARN,
                    "cluster-version",
                    "ClusterVersion reports Progressing=True — an update is "
                    "already in flight.",
                    "Let the current update finish (or fail and be fixed) "
                    f"before planning the move to 5.0. {note}".strip(),
                )
            )
        retrieved = _condition(doc, "RetrievedUpdates")
        if retrieved and str(retrieved.get("status")) == "False":
            note = _condition_note(retrieved)
            findings.append(
                Finding(
                    WARN,
                    "cluster-version",
                    "ClusterVersion reports RetrievedUpdates=False — available "
                    "updates could not be retrieved.",
                    "The 5.0 update may not be visible until retrieval works "
                    "again; check the upstream/update service reachability "
                    f"and the channel. {note}".strip(),
                )
            )
        channel = str((doc.get("spec", {}) or {}).get("channel") or "").strip()
        if channel and _CHANNEL_4X_RE.search(channel):
            findings.append(
                Finding(
                    WARN,
                    "cluster-version",
                    f"Update channel is {channel}, pinned to a 4.x minor.",
                    "That channel will never offer OpenShift 5.0. Switch to "
                    "stable-5.0 when you are ready to take the update.",
                )
            )
    return findings


def check_cluster_operators(docs):
    """Cluster operators that are not healthy, from `oc get clusteroperators`.

    The upgrade checklist's first gate: every cluster operator Available,
    none Degraded, before the platform moves.
      - Degraded=True or Available=False is a BLOCKER: part of the
        operand is non-functional and needs an administrator — updating
        on top of it compounds the problem. (Both at once is one
        finding, not two.)
      - Upgradeable=False is a BLOCKER: the operator says it is not
        safe to update in the current cluster state, and the Cluster
        Version Operator holds minor-version updates for it.
        True/Unknown/missing allows updates and is not flagged.
      - Progressing=True is a WARN: the operator is mid-rollout; let
        it settle before starting the 5.0 update.
    A healthy operator (Available, not Degraded, not Progressing)
    produces no finding — there are dozens of them, and OK spam would
    bury the findings that matter. Missing conditions are not flagged.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "ClusterOperator":
            continue
        name = (doc.get("metadata", {}) or {}).get("name", "<unknown>")
        degraded = _condition(doc, "Degraded")
        available = _condition(doc, "Available")
        is_degraded = degraded and str(degraded.get("status")) == "True"
        is_unavailable = available and str(available.get("status")) == "False"
        if is_degraded or is_unavailable:
            states = []
            if is_degraded:
                states.append("Degraded=True")
            if is_unavailable:
                states.append("Available=False")
            notes = " ".join(
                note
                for note in (
                    _condition_note(degraded) if is_degraded else "",
                    _condition_note(available) if is_unavailable else "",
                )
                if note
            )
            findings.append(
                Finding(
                    BLOCKER,
                    "cluster-operators",
                    f"Cluster operator {name} is not healthy "
                    f"({', '.join(states)}).",
                    "Fix this operator before updating to 5.0 — part of "
                    "its operand is non-functional and needs an "
                    f"administrator, and the update will not fix it. {notes}".strip(),
                )
            )
        upgradeable = _condition(doc, "Upgradeable")
        if upgradeable and str(upgradeable.get("status")) == "False":
            note = _condition_note(upgradeable)
            findings.append(
                Finding(
                    BLOCKER,
                    "cluster-operators",
                    f"Cluster operator {name} reports Upgradeable=False.",
                    "The operator says it is not safe to update in the "
                    "current cluster state, so the minor-version update "
                    "to 5.0 is held until this clears. "
                    f"{note}".strip(),
                )
            )
        progressing = _condition(doc, "Progressing")
        if (
            progressing
            and str(progressing.get("status")) == "True"
            and not (is_degraded or is_unavailable)
        ):
            note = _condition_note(progressing)
            findings.append(
                Finding(
                    WARN,
                    "cluster-operators",
                    f"Cluster operator {name} reports Progressing=True — "
                    "it is mid-rollout.",
                    "Let it settle to Available and not Progressing "
                    f"before starting the 5.0 update. {note}".strip(),
                )
            )
    return findings


def check_machine_config_pools(docs):
    """Machine config pools that are not settled, from `oc get mcp -o yaml`.

    The checklist's second gate: every pool Updated, none degraded,
    before the platform moves (nodes reboot as pools roll).
      - Degraded=True, or a non-zero degradedMachineCount, is a
        BLOCKER: at least one node failed to apply its config, and
        the update rolls new configs onto the same pool.
      - Updating=True is a WARN: the pool is mid-rollout; wait for
        Updated before starting the 5.0 update.
      - Updated=False (and not Updating or Degraded) is a WARN: the
        pool has not applied its current config yet.
      - spec.paused is a WARN: a paused pool does not roll out
        config changes, so its nodes would not take the update's
        node configs until it is unpaused — unpause it, or make the
        pause a deliberate, scheduled part of the update plan.
    A settled pool produces no finding. Missing conditions are not
    flagged beyond the degraded count, which stands on its own.
    """
    findings = []
    for doc in _iter_docs(docs):
        if doc.get("kind") != "MachineConfigPool":
            continue
        name = (doc.get("metadata", {}) or {}).get("name", "<unknown>")
        status = doc.get("status", {}) or {}
        degraded = _condition(doc, "Degraded")
        is_degraded = degraded and str(degraded.get("status")) == "True"
        degraded_count = status.get("degradedMachineCount")
        has_degraded_nodes = (
            isinstance(degraded_count, (int, float)) and degraded_count > 0
        )
        if is_degraded or has_degraded_nodes:
            count_note = (
                f" {int(degraded_count)} node(s) are degraded."
                if has_degraded_nodes
                else ""
            )
            note = _condition_note(degraded) if is_degraded else ""
            findings.append(
                Finding(
                    BLOCKER,
                    "machine-config-pools",
                    f"Machine config pool {name} is degraded.",
                    "At least one node failed to apply its machine "
                    "config. Fix the degraded node(s) before updating "
                    f"to 5.0 — the update rolls new configs onto this "
                    f"pool.{count_note} {note}".strip(),
                )
            )
        updating = _condition(doc, "Updating")
        is_updating = updating and str(updating.get("status")) == "True"
        if is_updating and not (is_degraded or has_degraded_nodes):
            findings.append(
                Finding(
                    WARN,
                    "machine-config-pools",
                    f"Machine config pool {name} is still Updating.",
                    "The pool is mid-rollout and its nodes are "
                    "rebooting. Wait for it to report Updated before "
                    "starting the 5.0 update.",
                )
            )
        updated = _condition(doc, "Updated")
        if (
            updated
            and str(updated.get("status")) == "False"
            and not is_updating
            and not (is_degraded or has_degraded_nodes)
        ):
            findings.append(
                Finding(
                    WARN,
                    "machine-config-pools",
                    f"Machine config pool {name} is not Updated.",
                    "The pool has not applied its current machine "
                    "config yet. Let it finish (or find out why it "
                    "has not) before starting the 5.0 update.",
                )
            )
        if (doc.get("spec", {}) or {}).get("paused"):
            findings.append(
                Finding(
                    WARN,
                    "machine-config-pools",
                    f"Machine config pool {name} is paused "
                    "(spec.paused).",
                    "A paused pool does not roll out config changes, "
                    "so its nodes would not take the update's node "
                    "configs. Unpause it before updating, or make "
                    "the pause a deliberate part of the update plan "
                    "with an unpause step scheduled.",
                )
            )
    return findings


def run_checks(nodes=None, machineconfigs=None, subscriptions=None, manifests=None):
    """Run every check over the inputs that were provided.

    `manifests` is a mixed bag of arbitrary documents (files, a scanned
    directory, live fetches), so every document-kind check runs over it.
    The other arguments are single-resource inputs from dedicated flags.
    """
    findings = []
    if nodes:
        findings += check_nodes(nodes)
    if machineconfigs:
        findings += check_machineconfigs(machineconfigs)
    if subscriptions:
        findings += check_subscriptions(subscriptions)
    if manifests:
        findings += check_deploymentconfigs(manifests)
        findings += check_image_content_source_policies(manifests)
        findings += check_policy_gen_templates(manifests)
        findings += check_cluster_extensions(manifests)
        findings += check_subscriptions(manifests)
        findings += check_machineconfigs(manifests)
        findings += check_oc_mirror_v1(manifests)
        findings += check_api_request_counts(manifests)
        findings += check_cluster_version(manifests)
        findings += check_cluster_operators(manifests)
        findings += check_machine_config_pools(manifests)
        findings += check_nodes(manifests)
    return findings


def summarize(findings):
    counts = {BLOCKER: 0, WARN: 0, OK: 0}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    return counts


def verdict(findings):
    """One-line answer: is this ready for OpenShift 5.0?"""
    if any(f.severity == BLOCKER for f in findings):
        return "NOT READY"
    if any(f.severity == WARN for f in findings):
        return "READY WITH WARNINGS"
    return "READY"
