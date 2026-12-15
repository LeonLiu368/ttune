"""The evals-viewer experiments: holdout tasks in a shared task set, three experiments, every run, nothing private."""

import gzip
import json
import re

import pytest

pytest.importorskip("evals_viewer")
pytest.importorskip("reportlab")

from evals_viewer.experiment import check, load  # noqa: E402
from evals_viewer.site import build as build_site  # noqa: E402

from harbortask import build, experiments  # noqa: E402

AGENT_RUN = "20261109-0653-harbor-qwen3-4b-instruct"


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    root = tmp_path_factory.mktemp("evals-viewer")
    counts = experiments.export(root, task_limit=2)
    return root, counts


def test_export_writes_three_valid_experiments_over_one_task_set(repo):
    root, counts = repo
    assert counts["tasks"] == 4 and counts["experiments"] == 3
    ids = {build.task_id(c) for c in ("id-1-0000", "id-1-0001", "ood-1-0000", "ood-1-0001")}
    assert {p.name for p in (root / "task-sets" / experiments.TASK_SET).iterdir()} == ids
    for exp_id, *_ in experiments.EXPERIMENTS:
        assert check(root / "experiments" / exp_id, root) == [], exp_id
        data = load(root / "experiments" / exp_id, root)
        assert set(data["tasks"]) == ids and not (root / "experiments" / exp_id / "tasks").exists()
    task = load(root / "experiments" / "ttune-benefits-agent", root)["tasks"][build.task_id("id-1-0000")]
    assert task["title"] == "id-1-0000" and task["fields"]["split"] == "holdout-id" and task["fields"]["people"].isdigit()


def test_every_run_lands_in_the_experiment_for_how_it_ran(repo):
    root, counts = repo
    runs = {e: set(load(root / "experiments" / e, root)["runs"]) for e, *_ in experiments.EXPERIMENTS}
    results = {p.name for p in experiments.RESULTS_DIR.iterdir() if (p / "summary.json").is_file()}
    assert set().union(*runs.values()) == results and counts["runs"] == len(results)
    assert AGENT_RUN in runs["ttune-benefits-agent"]
    agent = load(root / "experiments" / "ttune-benefits-agent", root)["runs"][AGENT_RUN]
    assert agent["name"] == "qwen3-4b-instruct" and agent["date"] == "2026-11-09" and agent["harness"] == "terminus-2"
    assert (agent["dir"] / "report.md").is_file() and agent["links"][0]["url"].endswith(AGENT_RUN)
    assert len(agent["trials"]) == 4 and all(t["status"] in ("pass", "partial", "fail", "error", "skipped") for t in agent["trials"])


def test_trials_carry_steps_scores_and_the_answer_against_policyengine(repo):
    root, _ = repo
    task = build.task_id("id-1-0000")
    path = root / "experiments" / "ttune-benefits-agent" / "runs" / AGENT_RUN / "trials" / f"{task}.json.gz"
    detail = json.loads(gzip.decompress(path.read_bytes()))
    table = next(p for p in detail["panels"] if p["kind"] == "table")
    assert table["columns"][:2] == ["Program", "Who"] and table["rows"][0][0] == "SNAP"
    assert all(isinstance(r[-1], dict) and r[-1]["status"] in ("pass", "partial", "fail", "skipped") for r in table["rows"])
    assert detail["steps"] and detail["phases"]


def test_nothing_private_goes_out(repo):
    root, _ = repo
    text = "\n".join(p.read_text() for p in root.rglob("*") if p.is_file() and p.suffix in (".yaml", ".jsonl", ".md", ".json"))
    splits = {t["fields"]["split"] for e, *_ in experiments.EXPERIMENTS for t in load(root / "experiments" / e, root)["tasks"].values()}
    assert splits == {"holdout-id", "holdout-ood"}  # train and validation answers stay secret
    assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|Bearer [A-Za-z0-9]", text)
    assert experiments.api_error("HTTP 500 from https://example.com/v1?key=abc") == "API error"
    assert experiments.api_error("Read timed out") == "API timeout"


def test_verdicts():
    assert experiments.verdict(True, False)["text"] == "false denial"
    assert experiments.verdict(False, True)["text"] == "false approval"
    assert experiments.verdict("unknown", "unknown")["status"] == "pass"
    assert experiments.verdict("unknown", True)["status"] == "fail"
    assert experiments.verdict(True, None)["status"] == "skipped"


def test_the_experiments_build_into_a_site(repo, tmp_path):
    root, _ = repo
    result = build_site(root, tmp_path / "site", links=False)
    assert result["experiments"] == 3 and result["tasks"] == 12
    assert (tmp_path / "site" / "data" / "e" / "ttune-benefits-agent.json").is_file()
