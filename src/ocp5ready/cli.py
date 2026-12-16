"""Command-line entry point for openshift-5-readiness.

Three ways to feed it data:
  1. Files:  ocp5ready --nodes nodes.yaml --manifests app.yaml ...
     (produce them with: oc get nodes -o yaml > nodes.yaml, etc.)
  2. Scan:   ocp5ready --scan ./my-gitops-repo
     (recursively reads every .yaml/.yml in the directory)
  3. Live:   ocp5ready --live
     (runs `oc get ... -o yaml` for you; `oc` must be logged in already)

Output is plain English: BLOCKER lines first, then WARNINGs, then OK,
a summary count, and a one-line verdict — "OpenShift 5.0 readiness: ...".
Exit code is 1 if any BLOCKER is found, so it can gate a script or CI job.
"""

import argparse
import os
import subprocess
import sys

import yaml

from . import __version__
from .checks import BLOCKER, OK, WARN, run_checks, summarize, verdict

# (bucket, `oc get` arguments) pairs fetched in --live mode.
_LIVE = [
    ("nodes", ["get", "nodes", "-o", "yaml"]),
    ("manifests", ["get", "deploymentconfig", "-A", "-o", "yaml"]),
    ("manifests", ["get", "imagecontentsourcepolicy", "-o", "yaml"]),
    ("manifests", ["get", "policygentemplate", "-A", "-o", "yaml"]),
    ("subscriptions", ["get", "subscription", "-A", "-o", "yaml"]),
    ("machineconfigs", ["get", "machineconfig", "-o", "yaml"]),
    ("manifests", ["get", "apirequestcounts", "-o", "yaml"]),
    ("manifests", ["get", "clusterversion", "-o", "yaml"]),
    ("manifests", ["get", "clusteroperators", "-o", "yaml"]),
    ("manifests", ["get", "machineconfigpools", "-o", "yaml"]),
]

_ORDER = {BLOCKER: 0, WARN: 1, OK: 2}


def _flatten(doc):
    """Expand a parsed YAML value into a flat list of resource documents."""
    if doc is None:
        return []
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        docs = []
        for item in doc["items"]:
            docs += _flatten(item)
        return docs
    if isinstance(doc, list):
        docs = []
        for item in doc:
            docs += _flatten(item)
        return docs
    return [doc]


def _load_file_docs(path):
    with open(path, "r", encoding="utf-8") as fh:
        docs = []
        for doc in yaml.safe_load_all(fh):
            docs += _flatten(doc)
        return docs


def _load_live(oc_args):
    out = subprocess.run(
        ["oc"] + oc_args, capture_output=True, text=True, check=True
    )
    docs = []
    for doc in yaml.safe_load_all(out.stdout):
        docs += _flatten(doc)
    return docs


def _scan_files(root):
    paths = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for filename in filenames:
            if filename.endswith((".yaml", ".yml")):
                paths.append(os.path.join(dirpath, filename))
    return sorted(paths)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ocp5ready",
        description="Plain-English readiness checks for updating to OpenShift 5.0.",
    )
    parser.add_argument("--nodes", help="YAML file from `oc get nodes -o yaml`")
    parser.add_argument(
        "--machineconfigs", help="YAML file from `oc get machineconfig -o yaml`"
    )
    parser.add_argument(
        "--subscriptions", help="YAML file from `oc get subscription -A -o yaml`"
    )
    parser.add_argument(
        "--manifests",
        action="append",
        default=[],
        metavar="FILE",
        help="YAML file with any manifests to check (repeatable)",
    )
    parser.add_argument(
        "--scan",
        metavar="DIR",
        help="Recursively check every .yaml/.yml under DIR (e.g. a GitOps repo)",
    )
    parser.add_argument(
        "--live", action="store_true", help="Query a live cluster with `oc`"
    )
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    buckets = {"nodes": [], "machineconfigs": [], "subscriptions": [], "manifests": []}
    have_input = False
    try:
        if args.live:
            for bucket, oc_args in _LIVE:
                try:
                    buckets[bucket] += _load_live(oc_args)
                except Exception as exc:  # oc missing / not logged in / resource absent
                    print(
                        f"WARN: could not fetch `oc {' '.join(oc_args)}` "
                        f"from live cluster: {exc}"
                    )
                have_input = True
        else:
            if args.nodes:
                buckets["nodes"] += _load_file_docs(args.nodes)
                have_input = True
            if args.machineconfigs:
                buckets["machineconfigs"] += _load_file_docs(args.machineconfigs)
                have_input = True
            if args.subscriptions:
                buckets["subscriptions"] += _load_file_docs(args.subscriptions)
                have_input = True
            for path in args.manifests:
                buckets["manifests"] += _load_file_docs(path)
                have_input = True
            if args.scan:
                for path in _scan_files(args.scan):
                    buckets["manifests"] += _load_file_docs(path)
                have_input = True
    except OSError as exc:
        print(f"Error: could not read input: {exc}")
        return 2

    if not have_input:
        parser.print_help()
        print(
            "\nNothing to check: pass at least one file, --scan a directory, "
            "or use --live."
        )
        return 2
    if sum(len(docs) for docs in buckets.values()) == 0:
        print("Nothing to check: the inputs contained no YAML documents.")
        return 2

    findings = run_checks(
        nodes=buckets["nodes"],
        machineconfigs=buckets["machineconfigs"],
        subscriptions=buckets["subscriptions"],
        manifests=buckets["manifests"],
    )
    for f in sorted(findings, key=lambda f: _ORDER[f.severity]):
        print(f"[{f.severity}] ({f.check}) {f.title}")
        print(f"  {f.detail}")
    counts = summarize(findings)
    print(
        f"\nSummary: {counts[BLOCKER]} blocker(s), {counts[WARN]} warning(s), "
        f"{counts[OK]} OK."
    )
    print(f"OpenShift 5.0 readiness: {verdict(findings)}")
    return 1 if counts[BLOCKER] else 0


if __name__ == "__main__":
    sys.exit(main())
