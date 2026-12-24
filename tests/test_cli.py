"""CLI input handling: plain-English errors, never a silent READY.

A file named explicitly must be usable YAML resources. A `--scan`
skips files it cannot parse (Helm templates in a GitOps repo, say),
names each one, and still checks the rest.
"""

from ocp5ready.cli import main

DEPLOYMENTCONFIG = """\
apiVersion: apps.openshift.io/v1
kind: DeploymentConfig
metadata:
  name: web
  namespace: prod
"""

NODE_OBSERVABILITY = """\
apiVersion: operators.coreos.com/v1alpha1
kind: Subscription
metadata:
  name: node-observability-operator
  namespace: openshift-operators
spec:
  name: node-observability-operator
"""


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_malformed_yaml_is_a_plain_english_error(tmp_path, capsys):
    path = _write(tmp_path, "bad.yaml", "kind: DeploymentConfig\nmetadata: [unclosed\n")
    assert main(["--manifests", path]) == 2
    out = capsys.readouterr().out
    assert "is not valid YAML" in out
    assert "line" in out
    assert "-o yaml" in out
    assert "READY" not in out


def test_missing_file_names_the_flag_and_file(tmp_path, capsys):
    path = str(tmp_path / "nope.yaml")
    assert main(["--nodes", path]) == 2
    out = capsys.readouterr().out
    assert "--nodes" in out
    assert "nope.yaml" in out


def test_plain_table_output_is_not_a_silent_ready(tmp_path, capsys):
    path = _write(tmp_path, "nodes.yaml", "NAME    STATUS\nnode-1  Ready\n")
    assert main(["--nodes", path]) == 2
    out = capsys.readouterr().out
    assert "does not look like" in out
    assert "oc get nodes -o yaml" in out
    assert "READY" not in out


def test_empty_explicit_file_is_an_error(tmp_path, capsys):
    path = _write(tmp_path, "empty.yaml", "")
    assert main(["--manifests", path]) == 2
    assert "is empty" in capsys.readouterr().out


def test_multi_document_file_is_checked(tmp_path, capsys):
    path = _write(
        tmp_path,
        "manifests.yaml",
        DEPLOYMENTCONFIG
        + "---\n"
        + "apiVersion: operator.openshift.io/v1alpha1\n"
        + "kind: ImageContentSourcePolicy\n"
        + "metadata:\n  name: mirror-config\n",
    )
    assert main(["--manifests", path]) == 0
    out = capsys.readouterr().out
    assert "DeploymentConfig prod/web" in out
    assert "ImageContentSourcePolicy mirror-config" in out
    assert "READY WITH WARNINGS" in out


def test_blocker_exits_1(tmp_path, capsys):
    path = _write(tmp_path, "subscriptions.yaml", NODE_OBSERVABILITY)
    assert main(["--subscriptions", path]) == 1
    out = capsys.readouterr().out
    assert "[BLOCKER]" in out
    assert "NOT READY" in out


def test_scan_skips_unparseable_files_and_checks_the_rest(tmp_path, capsys):
    _write(tmp_path, "good.yaml", DEPLOYMENTCONFIG)
    _write(tmp_path, "template.yaml", "kind: ConfigMap\ndata:\n  x: {{ .Values.x }}\n")
    _write(tmp_path, "empty.yaml", "")
    assert main(["--scan", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "skipped a file during --scan" in out
    assert "template.yaml" in out
    assert "empty.yaml" not in out
    assert "DeploymentConfig prod/web" in out
    assert "READY WITH WARNINGS" in out


def test_scan_of_missing_directory_is_an_error(tmp_path, capsys):
    assert main(["--scan", str(tmp_path / "nope")]) == 2
    assert "does not exist" in capsys.readouterr().out


def test_scan_with_nothing_usable_is_an_error(tmp_path, capsys):
    _write(tmp_path, "bad.yaml", "metadata: [unclosed\n")
    assert main(["--scan", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert "skipped a file during --scan" in out
    assert "Nothing to check" in out
    assert "READY" not in out
