"""The evals-viewer bundle: the holdout tasks with their files and facets, every run's trials, and nothing private."""

import gzip
import json

import pytest

pytest.importorskip("evals_viewer")
pytest.importorskip("reportlab")

from evals_viewer.bundle import load, validate  # noqa: E402
from evals_viewer.site import build as build_site  # noqa: E402

from harbortask import build, bundle  # noqa: E402


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    out = tmp_path_factory.mktemp("bundle") / "b"
    counts = bundle.export(out, task_limit=2)
    return out, counts


def test_export_writes_a_valid_bundle_of_holdout_tasks(exported):
    out, counts = exported
    assert validate(out) == []
    data = load(out)
    assert counts["tasks"] == 4 and set(data["tasks"]) == {build.task_id(c) for c in ("id-1-0000", "id-1-0001", "ood-1-0000", "ood-1-0001")}
    task = data["tasks"][build.task_id("id-1-0000")]
    assert task["category"] == "harbor" and task["title"] == "id-1-0000" and task["facets"]["split"] == "holdout-id"
    groups = {f["path"]: f["group"] for f in task["files"]}
    assert groups["instruction.md"] == "Prompt" and groups["tests/truth.json"] == "Verification"
    assert any(g == "Documents" and p.endswith(".pdf") for p, g in groups.items())
    assert {s["title"] for s in task["overview"]} >= {"Household", "PolicyEngine's answer"}
    assert {f["key"] for f in data["meta"]["facets"]} >= {"split", "family", "issues"}


def test_every_run_becomes_a_run_in_its_experiment(exported):
    out, counts = exported
    data = load(out)
    results = sorted(p.name for p in bundle.RESULTS_DIR.iterdir() if (p / "summary.json").is_file())
    assert sorted(data["runs"]) == results and counts["runs"] == len(results)
    agent = data["runs"]["20261109-0653-harbor-qwen3-4b-instruct"]
    assert agent["experiment"] == "agent-holdout" and agent["agent"] == "terminus-2" and agent["report"] == "report.md"
    assert len(agent["trials"]) == 4 and all(t["status"] in ("pass", "partial", "fail", "error", "skipped") for t in agent["trials"])
    one_reply = next(r for r in data["runs"].values() if r["experiment"] == "one-reply-text")
    assert one_reply["agent"] == "one reply"


def test_trials_carry_turns_and_the_answer_against_policyengine(exported):
    out, _ = exported
    run, task = "20261109-0653-harbor-qwen3-4b-instruct", build.task_id("id-1-0000")
    detail = json.loads(gzip.decompress((out / "runs" / run / "trials" / f"{task}.json.gz").read_bytes()))
    table = next(p for p in detail["panels"] if p["kind"] == "table")
    assert table["columns"][:2] == ["Program", "Who"] and table["rows"][0][0] == "SNAP"
    assert all(isinstance(r[-1], dict) and r[-1]["status"] in ("pass", "partial", "fail", "skipped") for r in table["rows"])
    assert detail["steps"] and detail["phases"]


def test_verdicts():
    assert bundle.verdict(True, False)["text"] == "false denial"
    assert bundle.verdict(False, True)["text"] == "false approval"
    assert bundle.verdict("unknown", "unknown")["status"] == "pass"
    assert bundle.verdict("unknown", True)["status"] == "fail"
    assert bundle.verdict(True, None)["status"] == "skipped"


def test_the_bundle_builds_into_a_site(exported, tmp_path):
    out, _ = exported
    result = build_site(out, tmp_path / "site")
    assert result["tasks"] == 4 and (tmp_path / "site" / "data" / "experiments" / "agent-holdout.json").is_file()
