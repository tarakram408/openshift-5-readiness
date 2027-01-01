from ocp5ready.checks import (
    BLOCKER,
    OK,
    WARN,
    Finding,
    check_api_request_counts,
    check_cluster_extensions,
    check_cluster_operators,
    check_cluster_version,
    check_deploymentconfigs,
    check_image_content_source_policies,
    check_machine_config_pools,
    check_machineconfigs,
    check_nodes,
    check_oc_mirror_v1,
    check_policy_gen_templates,
    check_subscriptions,
    run_checks,
    summarize,
    verdict,
)


def _doc(kind, name, namespace=None, spec=None):
    doc = {"apiVersion": "v1", "kind": kind, "metadata": {"name": name}, "spec": spec or {}}
    if namespace:
        doc["metadata"]["namespace"] = namespace
    return doc


# --- DeploymentConfig -------------------------------------------------------


def test_deploymentconfig_warns():
    docs = [_doc("DeploymentConfig", "web", namespace="prod")]
    findings = check_deploymentconfigs(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "prod/web" in findings[0].title
    assert "Deployment" in findings[0].detail


def test_plain_deployment_is_not_flagged():
    docs = [_doc("Deployment", "web", namespace="prod")]
    assert check_deploymentconfigs(docs) == []


# --- ImageContentSourcePolicy -----------------------------------------------


def test_imagecontentsourcepolicy_warns():
    docs = [_doc("ImageContentSourcePolicy", "mirror-config")]
    findings = check_image_content_source_policies(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "ImageDigestMirrorSet" in findings[0].detail


def test_no_icsp_no_finding():
    docs = [_doc("ImageDigestMirrorSet", "mirror-config")]
    assert check_image_content_source_policies(docs) == []


# --- PolicyGenTemplate -------------------------------------------------------


def test_policygentemplate_warns():
    docs = [_doc("PolicyGenTemplate", "common-policies", namespace="ztp")]
    findings = check_policy_gen_templates(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "PolicyGenerator" in findings[0].detail


# --- ClusterExtension --------------------------------------------------------


def test_clusterextension_with_serviceaccount_warns():
    docs = [
        _doc(
            "ClusterExtension",
            "gitops",
            spec={"namespace": "openshift-gitops", "serviceAccount": {"name": "sa"}},
        )
    ]
    findings = check_cluster_extensions(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "serviceAccount" in findings[0].title


def test_clusterextension_without_serviceaccount_is_clean():
    docs = [_doc("ClusterExtension", "gitops", spec={"namespace": "openshift-gitops"})]
    assert check_cluster_extensions(docs) == []


# --- Subscriptions -----------------------------------------------------------


def test_node_observability_subscription_blocks():
    docs = [
        _doc(
            "Subscription",
            "node-observability-operator",
            namespace="openshift-operators",
            spec={"name": "node-observability-operator", "channel": "alpha"},
        )
    ]
    findings = check_subscriptions(docs)
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER


def test_ordinary_subscription_is_clean():
    docs = [
        _doc(
            "Subscription",
            "openshift-gitops-operator",
            namespace="openshift-operators",
            spec={"name": "openshift-gitops-operator", "channel": "latest"},
        )
    ]
    assert check_subscriptions(docs) == []


# --- Nodes -------------------------------------------------------------------


def _node(
    name, os_image=None, labels=None, ready=None, unschedulable=None, conditions=None
):
    node = {
        "apiVersion": "v1",
        "kind": "Node",
        "metadata": {"name": name, "labels": labels or {}},
        "status": {"nodeInfo": {}},
    }
    if os_image:
        node["status"]["nodeInfo"]["osImage"] = os_image
    if ready is not None:
        node["status"]["conditions"] = [
            {
                "type": "Ready",
                "status": ready,
                "reason": "KubeletNotReady" if ready != "True" else "KubeletReady",
                "message": "kubelet is posting ready status"
                if ready == "True"
                else "PLEG is not healthy",
            }
        ]
    if conditions:
        node["status"].setdefault("conditions", []).extend(conditions)
    if unschedulable is not None:
        node["spec"] = {"unschedulable": unschedulable}
    return node


def test_node_beta_zone_label_warns():
    nodes = [
        _node(
            "node-1",
            labels={
                "failure-domain.beta.kubernetes.io/zone": "us-east-1a",
                "topology.kubernetes.io/zone": "us-east-1a",
            },
        )
    ]
    findings = check_nodes(nodes)
    assert any(f.severity == WARN and "topology.kubernetes.io" in f.detail for f in findings)


def test_node_rhcos9_warns():
    nodes = [_node("node-1", os_image="Red Hat Enterprise Linux CoreOS 9.6.20250804-0 (Plow)")]
    findings = check_nodes(nodes)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "5.3" in findings[0].detail


def test_node_rhcos10_is_ok():
    nodes = [_node("node-2", os_image="Red Hat Enterprise Linux CoreOS 10.2.20251103-0")]
    findings = check_nodes(nodes)
    assert [f.severity for f in findings] == [OK]


def test_node_without_osimage_gives_no_os_finding():
    assert check_nodes([_node("node-1")]) == []


def test_nodes_from_list_document():
    doc = {"apiVersion": "v1", "kind": "List", "items": [_node("node-1"), _node("node-2")]}
    assert check_nodes(doc) == []


def test_no_nodes_no_findings():
    assert check_nodes([]) == []
    assert check_nodes(None) == []


def test_node_not_ready_blocks_with_reason_and_message():
    findings = check_nodes([_node("node-1", ready="False")])
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "Ready=False" in findings[0].title
    assert "KubeletNotReady" in findings[0].detail
    assert "PLEG is not healthy" in findings[0].detail


def test_node_ready_unknown_blocks():
    findings = check_nodes([_node("node-1", ready="Unknown")])
    assert [f.severity for f in findings] == [BLOCKER]
    assert "Ready=Unknown" in findings[0].title


def test_node_ready_true_is_clean():
    assert check_nodes([_node("node-1", ready="True")]) == []


def test_node_without_ready_condition_is_not_flagged():
    # A manifest template with no status: health is not assumed.
    assert check_nodes([_node("node-1")]) == []


def test_cordoned_node_warns():
    findings = check_nodes([_node("node-1", ready="True", unschedulable=True)])
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "cordoned" in findings[0].title


def test_schedulable_node_is_clean():
    assert check_nodes([_node("node-1", ready="True", unschedulable=False)]) == []


def test_not_ready_and_cordoned_node_gets_both_findings():
    findings = check_nodes([_node("node-1", ready="False", unschedulable=True)])
    assert [f.severity for f in findings] == [BLOCKER, WARN]


def test_non_node_kind_is_not_treated_as_a_node():
    doc = _doc("Deployment", "web", spec={"unschedulable": True})
    doc["status"] = {"conditions": [{"type": "Ready", "status": "False"}]}
    assert check_nodes([doc]) == []


def test_node_disk_pressure_blocks_even_when_ready():
    node = _node(
        "node-1",
        ready="True",
        conditions=[
            {
                "type": "DiskPressure",
                "status": "True",
                "reason": "KubeletHasDiskPressure",
                "message": "kubelet has disk pressure",
            }
        ],
    )
    findings = check_nodes([node])
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "DiskPressure" in findings[0].title
    assert "disk space is low" in findings[0].detail
    assert "KubeletHasDiskPressure" in findings[0].detail


def test_node_multiple_pressures_collapse_into_one_finding():
    node = _node(
        "node-1",
        ready="True",
        conditions=[
            {"type": "MemoryPressure", "status": "True"},
            {"type": "PIDPressure", "status": "True"},
            {"type": "DiskPressure", "status": "False"},
        ],
    )
    findings = check_nodes([node])
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "MemoryPressure" in findings[0].title
    assert "PIDPressure" in findings[0].title
    assert "DiskPressure" not in findings[0].title


def test_node_network_unavailable_blocks():
    node = _node(
        "node-1",
        ready="True",
        conditions=[{"type": "NetworkUnavailable", "status": "True"}],
    )
    findings = check_nodes([node])
    assert [f.severity for f in findings] == [BLOCKER]
    assert "network is not correctly configured" in findings[0].detail


def test_node_pressures_false_are_clean():
    node = _node(
        "node-1",
        ready="True",
        conditions=[
            {"type": "MemoryPressure", "status": "False"},
            {"type": "DiskPressure", "status": "False"},
            {"type": "PIDPressure", "status": "False"},
            {"type": "NetworkUnavailable", "status": "False"},
        ],
    )
    assert check_nodes([node]) == []


def test_node_pressure_unknown_is_not_flagged():
    # Only a definite True means the kubelet is struggling; nothing is
    # assumed from an Unknown or missing pressure condition.
    node = _node(
        "node-1",
        ready="True",
        conditions=[{"type": "DiskPressure", "status": "Unknown"}],
    )
    assert check_nodes([node]) == []


def test_not_ready_node_under_pressure_gets_both_blockers():
    node = _node(
        "node-1",
        ready="False",
        conditions=[{"type": "MemoryPressure", "status": "True"}],
    )
    findings = check_nodes([node])
    assert [f.severity for f in findings] == [BLOCKER, BLOCKER]
    assert "not Ready" in findings[0].title
    assert "MemoryPressure" in findings[1].title


def test_run_checks_flags_not_ready_node_via_manifests():
    findings = run_checks(manifests=[_node("node-1", ready="False")])
    assert [f.severity for f in findings] == [BLOCKER]
    assert findings[0].check == "nodes"


# --- MachineConfigs ----------------------------------------------------------


def _machineconfig(content, name="99-worker-runtime"):
    return {
        "apiVersion": "machineconfiguration.openshift.io/v1",
        "kind": "MachineConfig",
        "metadata": {
            "name": name,
            "labels": {"machineconfiguration.openshift.io/role": "worker"},
        },
        "spec": {
            "config": {
                "storage": {
                    "files": [
                        {
                            "path": "/etc/crio/crio.conf.d/10-runtime.conf",
                            "contents": {"inline": content},
                        }
                    ]
                }
            }
        },
    }


def test_machineconfig_runc_warns():
    docs = [_machineconfig('[crio.runtime]\ndefault_runtime = "runc"\n')]
    findings = check_machineconfigs(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "crun" in findings[0].detail


def test_machineconfig_crun_is_not_flagged_as_runc():
    docs = [_machineconfig('[crio.runtime]\ndefault_runtime = "crun"\n')]
    assert check_machineconfigs(docs) == []


def test_machineconfig_without_runtime_is_clean():
    docs = [_machineconfig("some unrelated file content")]
    assert check_machineconfigs(docs) == []


def _machineconfig_base64(encoded, name="99-worker-runtime"):
    # How a real cluster carries it: Ignition contents.source data URI.
    doc = _machineconfig("")
    doc["metadata"]["name"] = name
    doc["spec"]["config"]["storage"]["files"][0]["contents"] = {
        "source": f"data:text/plain;charset=utf-8;base64,{encoded}"
    }
    return doc


def test_machineconfig_base64_runc_warns():
    # base64 of: [crio.runtime]\ndefault_runtime = "runc"\n
    doc = _machineconfig_base64(
        "W2NyaW8ucnVudGltZV0KZGVmYXVsdF9ydW50aW1lID0gInJ1bmMiCg=="
    )
    findings = check_machineconfigs([doc])
    assert len(findings) == 1
    assert findings[0].severity == WARN


def test_machineconfig_base64_crun_is_clean():
    # base64 of: [crio.runtime]\ndefault_runtime = "crun"\n
    doc = _machineconfig_base64(
        "W2NyaW8ucnVudGltZV0KZGVmYXVsdF9ydW50aW1lID0gImNydW4iCg=="
    )
    assert check_machineconfigs([doc]) == []


def test_machineconfig_malformed_base64_does_not_crash():
    doc = _machineconfig_base64("abc")
    assert check_machineconfigs([doc]) == []


def test_non_machineconfig_mentioning_runc_is_clean():
    # In a scanned repo, a ConfigMap/runbook mentioning runC is not a
    # node config pinning it.
    doc = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "runtime-notes", "namespace": "docs"},
        "data": {"notes": "we migrated every pool from runc to crun"},
    }
    assert check_machineconfigs([doc]) == []
    assert run_checks(manifests=[doc]) == []


# --- oc-mirror v1 configs ----------------------------------------------------


def _imageset(api_version, kind="ImageSetConfiguration", name="mirror-config"):
    return {
        "apiVersion": api_version,
        "kind": kind,
        "metadata": {"name": name},
        "mirror": {"platform": {"channels": [{"name": "stable-4.22"}]}},
    }


def test_oc_mirror_v1_imageset_warns():
    findings = check_oc_mirror_v1([_imageset("mirror.openshift.io/v1alpha2")])
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert findings[0].check == "oc-mirror-v1"
    assert "v2alpha1" in findings[0].detail
    assert "storageConfig" in findings[0].detail


def test_oc_mirror_v2_imageset_is_clean():
    assert check_oc_mirror_v1([_imageset("mirror.openshift.io/v2alpha1")]) == []


def test_oc_mirror_v1_delete_config_warns():
    findings = check_oc_mirror_v1(
        [_imageset("mirror.openshift.io/v1alpha2", kind="DeleteImageSetConfiguration")]
    )
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "DeleteImageSetConfiguration" in findings[0].title


def test_imageset_without_apiversion_is_not_flagged():
    doc = _imageset("mirror.openshift.io/v1alpha2")
    del doc["apiVersion"]
    assert check_oc_mirror_v1([doc]) == []


def test_other_kind_with_v1alpha2_is_not_flagged():
    doc = _imageset("mirror.openshift.io/v1alpha2", kind="ConfigMap")
    assert check_oc_mirror_v1([doc]) == []


def test_run_checks_flags_oc_mirror_v1_via_manifests():
    findings = run_checks(manifests=[_imageset("mirror.openshift.io/v1alpha2")])
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert verdict(findings) == "READY WITH WARNINGS"


# --- APIRequestCount ---------------------------------------------------------


def _apirequestcount(name, removed=None, count=10, agents=None):
    doc = {
        "apiVersion": "apiserver.openshift.io/v1",
        "kind": "APIRequestCount",
        "metadata": {"name": name},
        "spec": {"numberOfUsersToReport": 10},
        "status": {},
    }
    if removed is not None:
        doc["status"]["removedInRelease"] = removed
    if count is not None:
        doc["status"]["requestCount"] = count
    if agents:
        doc["status"]["last24h"] = [
            {"byUser": [{"userAgent": a, "username": "system:u", "requestCount": 1} for a in agents]}
        ]
    return doc


def test_api_removed_in_kubernetes_1_36_blocks():
    # OpenShift 5.0 runs Kubernetes 1.36, so an API removed in 1.36 is gone in 5.0.
    findings = check_api_request_counts(
        [_apirequestcount("csistoragecapacities.v1beta1.storage.k8s.io", "1.36", 37,
                          ["csi-external-provisioner/v5.0.0"])]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert findings[0].check == "api-request-counts"
    assert "csi-external-provisioner" in findings[0].detail


def test_api_removed_in_ocp_5_0_blocks():
    findings = check_api_request_counts(
        [_apirequestcount("widgets.v1.example.com", "5.0", 5)]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER


def test_api_removed_in_earlier_kubernetes_release_blocks():
    # Removed in 1.32 means already gone by 5.0 (Kubernetes 1.36) — a
    # saved file can carry such an entry, and it must not be reported
    # as a warning that "still works in 5.0".
    findings = check_api_request_counts(
        [_apirequestcount("widgets.v1beta1.example.com", "1.32", 9)]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "1.32" in findings[0].title
    assert "before OpenShift 5.0" in findings[0].title


def test_api_removed_in_ocp_4_x_blocks():
    findings = check_api_request_counts(
        [_apirequestcount("widgets.v1.example.com", "4.22", 9)]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER


def test_api_removed_in_ocp_5_1_warns():
    findings = check_api_request_counts(
        [_apirequestcount("widgets.v1.example.com", "5.1", 9)]
    )
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "5.1" in findings[0].title


def test_api_removed_in_later_release_warns():
    findings = check_api_request_counts(
        [_apirequestcount("flowschemas.v1beta2.flowcontrol.apiserver.k8s.io", "1.38", 3)]
    )
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "1.38" in findings[0].title


def test_api_without_removed_in_release_is_clean():
    assert check_api_request_counts(
        [_apirequestcount("csistoragecapacities.v1.storage.k8s.io", None, 1204)]
    ) == []


def test_api_with_zero_requests_is_clean():
    assert check_api_request_counts(
        [_apirequestcount("flowschemas.v1beta2.flowcontrol.apiserver.k8s.io", "1.38", 0)]
    ) == []


def test_api_without_request_count_is_flagged():
    # No requestCount recorded: assume it is in use rather than miss a removal.
    findings = check_api_request_counts(
        [_apirequestcount("csistoragecapacities.v1beta1.storage.k8s.io", "1.36", None)]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER


def test_non_apirequestcount_kind_is_clean():
    doc = _apirequestcount("csistoragecapacities.v1beta1.storage.k8s.io", "1.36", 37)
    doc["kind"] = "ConfigMap"
    assert check_api_request_counts([doc]) == []


def test_api_request_counts_from_list_document():
    doc = {
        "apiVersion": "apiserver.openshift.io/v1",
        "kind": "APIRequestCountList",
        "items": [_apirequestcount("csistoragecapacities.v1beta1.storage.k8s.io", "1.36", 37)],
    }
    findings = check_api_request_counts(doc)
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER


def test_run_checks_flags_api_via_manifests():
    findings = run_checks(
        manifests=[_apirequestcount("csistoragecapacities.v1beta1.storage.k8s.io", "1.36", 37)]
    )
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert verdict(findings) == "NOT READY"


# --- ClusterVersion ----------------------------------------------------------


def _clusterversion(conditions=None, channel=None):
    doc = {
        "apiVersion": "config.openshift.io/v1",
        "kind": "ClusterVersion",
        "metadata": {"name": "version"},
        "spec": {},
        "status": {"conditions": conditions or []},
    }
    if channel is not None:
        doc["spec"]["channel"] = channel
    return doc


def _cond(cond_type, status, reason=None, message=None):
    cond = {"type": cond_type, "status": status}
    if reason:
        cond["reason"] = reason
    if message:
        cond["message"] = message
    return cond


def test_upgradeable_false_blocks_with_reason_and_message():
    docs = [
        _clusterversion(
            [_cond("Upgradeable", "False", "AdminAckRequired",
                   "Kubernetes 1.36 removes several APIs.\nPlease check workloads.")],
            channel="stable-5.0",
        )
    ]
    findings = check_cluster_version(docs)
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert findings[0].check == "cluster-version"
    assert "AdminAckRequired" in findings[0].detail
    assert "Kubernetes 1.36 removes several APIs. Please check" in findings[0].detail


def test_upgradeable_true_or_missing_is_clean():
    assert check_cluster_version(
        [_clusterversion([_cond("Upgradeable", "True")], channel="stable-5.0")]
    ) == []
    # Absent/Unknown Upgradeable means updates are allowed; do not flag.
    assert check_cluster_version([_clusterversion([], channel="stable-5.0")]) == []
    assert check_cluster_version(
        [_clusterversion([_cond("Upgradeable", "Unknown")], channel="stable-5.0")]
    ) == []


def test_failing_true_blocks():
    docs = [_clusterversion([_cond("Failing", "True", "ClusterOperatorDegraded")],
                             channel="stable-5.0")]
    findings = check_cluster_version(docs)
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "ClusterOperatorDegraded" in findings[0].detail


def test_progressing_true_warns():
    docs = [_clusterversion([_cond("Progressing", "True", "WorkingTowards",
                                    "Working towards 4.22.3")], channel="stable-5.0")]
    findings = check_cluster_version(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "Working towards 4.22.3" in findings[0].detail


def test_retrieved_updates_false_warns():
    docs = [_clusterversion([_cond("RetrievedUpdates", "False", "RemoteFailed")],
                             channel="stable-5.0")]
    findings = check_cluster_version(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "RemoteFailed" in findings[0].detail


def test_channel_pinned_to_4x_warns():
    for channel in ("stable-4.22", "fast-4.21", "eus-4.20"):
        findings = check_cluster_version([_clusterversion([], channel=channel)])
        assert len(findings) == 1, channel
        assert findings[0].severity == WARN
        assert channel in findings[0].title
        assert "stable-5.0" in findings[0].detail


def test_channel_5_0_or_missing_is_clean():
    assert check_cluster_version([_clusterversion([], channel="stable-5.0")]) == []
    assert check_cluster_version([_clusterversion([])]) == []


def test_non_clusterversion_kind_is_clean():
    doc = _clusterversion([_cond("Upgradeable", "False")], channel="stable-4.22")
    doc["kind"] = "ConfigMap"
    assert check_cluster_version([doc]) == []


def test_run_checks_flags_clusterversion_via_manifests():
    findings = run_checks(
        manifests=[_clusterversion([_cond("Upgradeable", "False", "AdminAckRequired")],
                                   channel="stable-4.22")]
    )
    assert [f.severity for f in findings] == [BLOCKER, WARN]
    assert verdict(findings) == "NOT READY"


# --- ClusterOperator ---------------------------------------------------------


def _clusteroperator(name, conditions):
    return {
        "apiVersion": "config.openshift.io/v1",
        "kind": "ClusterOperator",
        "metadata": {"name": name},
        "status": {"conditions": conditions},
    }


def _healthy_operator(name="authentication"):
    return _clusteroperator(
        name,
        [
            _cond("Available", "True"),
            _cond("Progressing", "False"),
            _cond("Degraded", "False"),
            _cond("Upgradeable", "True"),
        ],
    )


def test_healthy_cluster_operator_is_clean():
    assert check_cluster_operators([_healthy_operator()]) == []


def test_degraded_and_unavailable_operator_is_one_blocker():
    docs = [
        _clusteroperator(
            "ingress",
            [
                _cond("Available", "False", "IngressUnavailable",
                      "The default ingress controller is not available."),
                _cond("Degraded", "True", "IngressDegraded",
                      "Some ingress pods are not ready."),
                _cond("Progressing", "True"),
            ],
        )
    ]
    findings = check_cluster_operators(docs)
    # Degraded + unavailable collapse into one finding; the Progressing
    # warning is suppressed because the BLOCKER already says fix it first.
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert findings[0].check == "cluster-operators"
    assert "ingress" in findings[0].title
    assert "Degraded=True" in findings[0].title
    assert "Available=False" in findings[0].title
    assert "IngressDegraded" in findings[0].detail


def test_operator_upgradeable_false_blocks():
    docs = [
        _clusteroperator(
            "kube-apiserver",
            [
                _cond("Available", "True"),
                _cond("Degraded", "False"),
                _cond("Upgradeable", "False", "AdminAckRequired",
                      "Acknowledge the removed APIs first."),
            ],
        )
    ]
    findings = check_cluster_operators(docs)
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "AdminAckRequired" in findings[0].detail


def test_operator_upgradeable_unknown_or_missing_is_clean():
    for conditions in (
        [_cond("Available", "True"), _cond("Upgradeable", "Unknown")],
        [_cond("Available", "True")],
        [],
    ):
        assert check_cluster_operators([_clusteroperator("dns", conditions)]) == []


def test_progressing_operator_warns():
    docs = [
        _clusteroperator(
            "monitoring",
            [
                _cond("Available", "True"),
                _cond("Degraded", "False"),
                _cond("Progressing", "True", "RollingOut",
                      "Rolling out the new prometheus image."),
            ],
        )
    ]
    findings = check_cluster_operators(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "RollingOut" in findings[0].detail


def test_non_clusteroperator_kind_is_clean():
    doc = _clusteroperator("ingress", [_cond("Degraded", "True")])
    doc["kind"] = "ConfigMap"
    assert check_cluster_operators([doc]) == []


# --- MachineConfigPool -------------------------------------------------------


def _mcp(name, conditions=None, degraded_count=None, paused=None):
    doc = {
        "apiVersion": "machineconfiguration.openshift.io/v1",
        "kind": "MachineConfigPool",
        "metadata": {"name": name},
        "spec": {},
        "status": {"conditions": conditions or []},
    }
    if degraded_count is not None:
        doc["status"]["degradedMachineCount"] = degraded_count
    if paused is not None:
        doc["spec"]["paused"] = paused
    return doc


def test_settled_pool_is_clean():
    docs = [
        _mcp(
            "worker",
            [
                _cond("Updated", "True"),
                _cond("Updating", "False"),
                _cond("Degraded", "False"),
            ],
            degraded_count=0,
            paused=False,
        )
    ]
    assert check_machine_config_pools(docs) == []


def test_degraded_pool_blocks_with_count():
    docs = [
        _mcp(
            "worker",
            [
                _cond("Updated", "False"),
                _cond("Updating", "True"),
                _cond("Degraded", "True", "NodeDegraded",
                      "Node worker-3 failed to apply its config."),
            ],
            degraded_count=1,
        )
    ]
    findings = check_machine_config_pools(docs)
    # One BLOCKER; the Updating/Updated warnings are suppressed.
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert findings[0].check == "machine-config-pools"
    assert "1 node(s) are degraded" in findings[0].detail
    assert "NodeDegraded" in findings[0].detail


def test_degraded_count_without_condition_blocks():
    findings = check_machine_config_pools([_mcp("worker", degraded_count=2)])
    assert len(findings) == 1
    assert findings[0].severity == BLOCKER
    assert "2 node(s) are degraded" in findings[0].detail


def test_updating_pool_warns():
    docs = [
        _mcp(
            "master",
            [_cond("Updated", "False"), _cond("Updating", "True"),
             _cond("Degraded", "False")],
            degraded_count=0,
        )
    ]
    findings = check_machine_config_pools(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "Updating" in findings[0].title


def test_not_updated_pool_warns():
    docs = [
        _mcp(
            "worker",
            [_cond("Updated", "False"), _cond("Updating", "False"),
             _cond("Degraded", "False")],
            degraded_count=0,
        )
    ]
    findings = check_machine_config_pools(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "not Updated" in findings[0].title


def test_paused_pool_warns():
    docs = [
        _mcp(
            "worker",
            [_cond("Updated", "True"), _cond("Updating", "False"),
             _cond("Degraded", "False")],
            degraded_count=0,
            paused=True,
        )
    ]
    findings = check_machine_config_pools(docs)
    assert len(findings) == 1
    assert findings[0].severity == WARN
    assert "paused" in findings[0].title


def test_pool_without_conditions_or_counts_is_clean():
    assert check_machine_config_pools([_mcp("worker")]) == []


def test_run_checks_flags_operators_and_pools_via_manifests():
    findings = run_checks(
        manifests=[
            _clusteroperator("ingress", [_cond("Degraded", "True")]),
            _mcp("worker", degraded_count=1),
            _healthy_operator(),
        ]
    )
    assert [f.severity for f in findings] == [BLOCKER, BLOCKER]
    assert verdict(findings) == "NOT READY"


# --- Aggregation and verdict -------------------------------------------------


def test_run_checks_and_verdict_not_ready():
    findings = run_checks(
        subscriptions=[
            _doc(
                "Subscription",
                "node-observability-operator",
                spec={"name": "node-observability-operator"},
            )
        ],
        manifests=[_doc("DeploymentConfig", "web", namespace="prod")],
    )
    counts = summarize(findings)
    assert counts[BLOCKER] == 1
    assert counts[WARN] == 1
    assert verdict(findings) == "NOT READY"


def test_verdict_ready_with_warnings():
    findings = [Finding(WARN, "x", "t", "d")]
    assert verdict(findings) == "READY WITH WARNINGS"


def test_verdict_ready_when_clean():
    findings = [Finding(OK, "x", "t", "d")]
    assert verdict(findings) == "READY"
    assert verdict([]) == "READY"
