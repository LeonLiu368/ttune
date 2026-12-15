"""Export ttune's results as evals-viewer experiments (`python -m harbortask experiments`).

evals-viewer (github.com/LeonLiu368/evals-viewer) publishes experiments through pull requests: each is a folder
with an experiment.yaml listing its tasks and runs. This writes, into a checkout of that repo:

- task-sets/ttune-benefits-holdout/<task>/: the 400 holdout tasks as harbortask builds them, shared by the three
  experiments below;
- experiments/ttune-benefits-<kind>/: one experiment per way of running the model (agent, one reply from the
  paperwork, one reply from a written summary), each with its runs from evals/results/ and every trial's steps or
  reply, scores, and the answer against PolicyEngine's.

Only the holdout goes out: train and validation answers are secret, and the evals-viewer repo is public.
"""

from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

from evals.run import RESULTS_DIR, ROOT
from harbortask import build
from harbortask.split import holdout_rows

EXPERIMENTS_FILE = ROOT / "evals" / "experiments.json"
SPLITS = {"id": "holdout-id", "ood": "holdout-ood"}
FAMILIES = {"none": "typical", "rare_shape": "rare shape", "threshold_edge": "threshold edge", "held_out_state": "held-out state"}
ISSUES = {"name_variant": "name written two ways", "rent_mismatch": "rent disagrees with the lease", "stale_stub": "stale pay stub",
          "partner_moved_out": "partner moved out", "missing_lease_page": "missing lease page",
          "missing_childcare_receipt": "missing childcare receipt", "missing_income_doc": "missing pay stubs"}
PROGRAMS = (("snap", "SNAP", "monthly_benefit", "/mo"), ("eitc", "EITC", "annual_amount", "/yr"),
            ("medicaid", "Medicaid", None, None), ("wic", "WIC", None, None))


def dollars(value, unit: str) -> str:
    return "amount unknown" if value is None else f"${value:,.0f}{unit}"


def api_error(text: str | None) -> str:
    """What kind of API error, never its text: provider messages can carry request details that shouldn't be public."""
    text = (text or "").lower()
    return "API timeout" if "timeout" in text or "timed out" in text else "rate limited" if "429" in text or "rate" in text else "API error"


def yes_no(value) -> str:
    return "unknown" if value == "unknown" else "yes" if value else "no"


# --- experiments -----------------------------------------------------------------------------------

def registry() -> dict:
    data = json.loads(EXPERIMENTS_FILE.read_text()) if EXPERIMENTS_FILE.is_file() else {}
    return {"experiments": data.get("experiments", {}), "notes": data.get("notes", {})}


def default_experiment(summary: dict) -> str:
    if summary.get("harness"):
        return "agent-holdout"
    households = [str(s.get("households") or "") for s in summary.get("sets", {}).values()]
    return "one-reply-docs" if any("data/documents" in h for h in households) else "one-reply-text"


def run_dirs(results_dir: Path) -> list[Path]:
    return sorted(p for p in results_dir.iterdir() if (p / "summary.json").is_file()) if results_dir.is_dir() else []


# --- tasks -----------------------------------------------------------------------------------------

def task_fields(row: dict, split: str) -> dict:
    h, truth = row["household"], row["truth"]
    issues = row["packet"]["issues"]
    return {
        "split": split, "family": FAMILIES.get(h.get("shift") or "none", h.get("shift")), "twists": [t.replace("_", " ") for t in h.get("twists") or []],
        "issues": sorted({ISSUES.get(i["kind"], i["kind"]) for i in issues}) or ["clean packet"],
        "state": h["state"], "people": str(len(h["members"])),
        "snap": yes_no(truth["snap"]["eligible"]), "eitc": yes_no(truth["eitc"]["eligible"]),
    }


FIELDS = [{"key": "split", "name": "Split"}, {"key": "family", "name": "Household type"},
          {"key": "twists", "name": "Twists", "many": True}, {"key": "issues", "name": "Distractors and gaps", "many": True},
          {"key": "state", "name": "State"}, {"key": "people", "name": "People"},
          {"key": "snap", "name": "SNAP answer"}, {"key": "eitc", "name": "EITC answer"}]
TASK_SET = "ttune-benefits-holdout"
# One experiment per way the model ran: (id, title, description, the evals experiment its runs come from).
EXPERIMENTS = [
    ("ttune-benefits-agent", "Benefits eligibility from paperwork, as an agent",
     "A model works as a caseworker in a terminal: it reads a household's application and documents (PDFs), can run "
     "benefits-calc (PolicyEngine as a calculator), and writes its SNAP, EITC, Medicaid and WIC decisions to "
     "/app/answer.json. 400 households: 200 typical, 200 unusual. Graded against PolicyEngine; a wrong "
     "\"not eligible\" costs double.", "agent-holdout", "terminus-2 agent"),
    ("ttune-benefits-one-reply-docs", "Benefits eligibility from paperwork, in one reply",
     "The same 400 households, but the model gets the documents as text in one prompt and answers in one reply, "
     "with no tools.", "one-reply-docs", "one reply, documents as text"),
    ("ttune-benefits-one-reply-summary", "Benefits eligibility from a written summary, in one reply",
     "The same 400 households described in a short written summary instead of documents; the model answers in one "
     "reply, with no tools.", "one-reply-text", "one reply, written summary"),
]


def task_summary(row: dict) -> str:
    h = row["household"]
    n = len(h["members"])
    issues = sorted({ISSUES.get(i["kind"], i["kind"]) for i in row["packet"]["issues"]})
    return f"{h['state']}, {n} {'person' if n == 1 else 'people'}, {FAMILIES.get(h.get('shift') or 'none')}" + (f"; {', '.join(issues)}" if issues else "")


# --- trials ----------------------------------------------------------------------------------------

def verdict(truth_value, said) -> dict:
    """A cell for the answer table: the model's decision against PolicyEngine's, coloured."""
    if said is None:
        return {"text": "no answer", "status": "skipped"}
    if truth_value == "unknown":
        return {"text": "flagged unknown", "status": "pass"} if said == "unknown" else {"text": "guessed past a gap", "status": "fail"}
    if said == "unknown":
        return {"text": "said unknown", "status": "partial"}
    if bool(said) == bool(truth_value):
        return {"text": "right", "status": "pass"}
    return {"text": "false denial" if truth_value else "false approval", "status": "fail"}


def answer_table(record: dict, truth: dict, members: list[dict]) -> dict:
    ok = record["status"] == "ok"
    ans = record.get("answer") if ok else None
    rows = []
    for key, label, amount_key, unit in PROGRAMS:
        if amount_key:
            t, a = truth.get(key, {}), (ans or {}).get(key) if ans else None
            said = None if a is None else a.get("eligible")
            said_text = "–" if a is None else yes_no(said) + (f" {dollars(a.get('amount'), unit)}" if said is True else "")
            true_text = yes_no(t.get("eligible")) + (f" {dollars(t.get(amount_key), unit)}" if t.get("eligible") is True else "")
            rows.append([label, "household", said_text, true_text, verdict(t.get("eligible"), said)])
        else:
            listed = set((ans or {}).get(key, {}).get("members", [])) if ans else set()
            maybe = set((ans or {}).get(key, {}).get("unknown", [])) if ans else set()
            eligible, undetermined = set(truth.get(key, {}).get("eligible_members", [])), set(truth.get(key, {}).get("unknown_members", []))
            for m in members:
                said = None if not ans else True if m["id"] in listed else "unknown" if m["id"] in maybe else False
                true = "unknown" if m["id"] in undetermined else m["id"] in eligible
                rows.append([label, f"{m.get('name', m['id'])}, {m['age']}", "–" if said is None else yes_no(said), yes_no(true), verdict(true, said)])
    return {"kind": "table", "title": "Answer vs PolicyEngine", "columns": ["Program", "Who", "Model says", "PolicyEngine", "Result"], "rows": rows}


def score_items(record: dict) -> list[list]:
    if record["status"] != "ok":
        return []
    s = record["score"]
    items = [["reward (evals scorer)", f"{s['reward']:.2f}"], ["eligibility", f"{s['eligibility']:.2f}"],
             ["amounts", "–" if s.get("amount") is None else f"{s['amount']:.2f}"]]
    if record.get("task_score"):
        items += [["task reward (verifier)", f"{record['task_score']['reward']:.2f}"],
                  ["missing information", f"{record['task_score']['missing_info']:.2f}"]]
    if record.get("parse_error"):
        items.append(["no readable answer", record["parse_error"]])
    return items


def trial_detail(record: dict, truth: dict, members: list[dict], trajectory: dict | None) -> dict:
    from evals_viewer.harbor import split_message

    panels = [answer_table(record, truth, members)]
    items = score_items(record)
    if items:
        panels.insert(0, {"kind": "kv", "title": "Scores", "items": items})
    if trajectory:
        steps = []
        for s in trajectory.get("steps", []):
            step = {k: v for k, v in {"id": s.get("id"), "source": s.get("source"), "time": s.get("time"), "message": s.get("message"),
                                      "reasoning": s.get("reasoning"), "calls": s.get("calls"), "output": s.get("output"),
                                      "tokens": s.get("tokens")}.items() if v not in (None, [], {}, "")}
            if s.get("source") == "agent":
                step.update(split_message(s.get("message") or ""))
            steps.append(step)
        exc = trajectory.get("exception")
        return {"started_at": trajectory.get("started_at"), "finished_at": trajectory.get("finished_at"),
                # The verifier's own rewards are in the Scores panel, beside the evals reward that ranks runs.
                "phases": [p for p in trajectory.get("phases", []) if p.get("started_at")],
                "exception": {"type": exc.get("type"), "message": exc.get("message")} if exc else None,
                "tokens": trajectory.get("tokens"), "steps": steps,
                "artifacts": [{"path": "app/answer.json", "size": len(trajectory["answer"]), "text": trajectory["answer"]}] if trajectory.get("answer") else [],
                "panels": panels}
    steps = [{"id": 1, "source": "agent", "message": record.get("reply") or "(no reply)"}] if record["status"] == "ok" else []
    return {"steps": steps, "panels": panels,
            "exception": {"type": "API error", "message": record.get("api_error", "")} if record["status"] != "ok" and "not run" not in (record.get("api_error") or "") else None}


def load_truths(run_dir: Path, set_: str, documents: dict[str, dict]) -> dict[str, dict]:
    """The answers a run was graded against: its own household file if it names one in the repo, else the documents."""
    summary = json.loads((run_dir / "summary.json").read_text())
    named = summary.get("sets", {}).get(set_, {}).get("households")
    path = (ROOT / named).resolve() if named else None
    if path and path.is_relative_to(ROOT) and path.is_file() and "data/documents" not in named:
        return {r["id"]: r["truth"] for r in map(json.loads, path.open())}
    return {cid: row["truth"] for cid, row in documents.items() if row["household"]["set"] == set_}


def export(repo: Path, results_dir: Path = RESULTS_DIR, task_limit: int | None = None, only: list[str] | None = None) -> dict:
    """Write the task set and the experiments into `repo` (a checkout of evals-viewer, or any folder)."""
    from evals_viewer.experiment import Experiment, status_of

    rows = {s: holdout_rows(split) for s, split in SPLITS.items()}
    documents = {r["id"]: r for s in rows for r in rows[s]}
    chosen = [(row, split) for set_, split in SPLITS.items() for row in rows[set_][:task_limit]]
    task_set = repo / "task-sets" / TASK_SET
    if task_set.exists():
        shutil.rmtree(task_set)
    task_set.mkdir(parents=True)
    for row, _ in chosen:
        build.build(row, task_set)

    reg = registry()
    listed = {run: exp for exp, e in reg["experiments"].items() for run in e.get("runs", [])}
    counts = {"tasks": len(chosen), "experiments": 0, "runs": 0, "trials": 0}
    for exp_id, title, description, source_exp, harness in EXPERIMENTS:
        if only and exp_id not in only:
            continue
        exp_dir = repo / "experiments" / exp_id
        if exp_dir.exists():
            shutil.rmtree(exp_dir)
        exp = Experiment(exp_dir, type="harbor", title=title, description=description, task_set=f"task-sets/{TASK_SET}")
        exp.set_source("ttune", "https://github.com/LeonLiu368/ttune")
        exp.set_fields(FIELDS)
        exp.set_file_groups([{"path": "environment/case/", "name": "Documents"}])
        for row, split in chosen:
            exp.add_task(build.task_id(row["id"]), title=row["id"], summary=task_summary(row), fields=task_fields(row, split), copy=False)
        for run_dir in run_dirs(results_dir):
            summary = json.loads((run_dir / "summary.json").read_text())
            if (listed.get(run_dir.name) or default_experiment(summary)) != source_exp:
                continue
            rid = run_dir.name
            info = summary.get("model_info") or {}
            exp.add_run(rid, name=(summary.get("model") or rid).replace("local/", ""), model=summary.get("model"),
                        harness=(summary.get("harness") or {}).get("agent") or harness, date=f"{rid[0:4]}-{rid[4:6]}-{rid[6:8]}",
                        note=reg["notes"].get(rid),
                        settings={k: v for k, v in {"max_tokens": summary.get("max_tokens"), "parameters": info.get("parameters"),
                                                    "weights": info.get("repo"), "prompt_version": summary.get("prompt_version")}.items() if v},
                        cost_usd=sum((s.get("cost_usd") or 0) for s in summary.get("sets", {}).values()) or None,
                        report=(run_dir / "comparison.md").read_text() if (run_dir / "comparison.md").is_file() else None,
                        links=[{"label": "Results in ttune", "url": f"https://github.com/LeonLiu368/ttune/tree/main/evals/results/{rid}"}])
            for set_ in SPLITS:
                path = run_dir / f"{set_}.jsonl"
                if not path.is_file():
                    continue
                truths = load_truths(run_dir, set_, documents)
                for line in path.open():
                    record = json.loads(line)
                    case = documents.get(record["id"])
                    task = build.task_id(record["id"])
                    if case is None or not exp.has_task(task):
                        continue
                    tpath = run_dir / "trajectories" / f"{task}.json.gz"
                    trajectory = json.loads(gzip.decompress(tpath.read_bytes())) if tpath.is_file() else None
                    ok = record["status"] == "ok"
                    skipped = not ok and "not run" in (record.get("api_error") or "")
                    agent = record.get("agent") or {}
                    usage = record.get("usage") or {}
                    exp.add_trial(rid, task, trial_id=task,
                                  status="skipped" if skipped else status_of(record["score"]["reward"] if ok else None, error=not ok),
                                  reward=record["score"]["reward"] if ok else None,
                                  scores={k: v for k, v in {"eligibility": record["score"]["eligibility"] if ok else None,
                                                            "amount": record["score"].get("amount") if ok else None,
                                                            "task reward": (record.get("task_score") or {}).get("reward"),
                                                            "missing info": (record.get("task_score") or {}).get("missing_info")}.items() if v is not None} or None,
                                  turns=agent.get("turns"), seconds=agent.get("seconds"),
                                  tokens={"input": usage.get("prompt_tokens") or 0, "output": usage.get("completion_tokens") or 0} if usage else None,
                                  note="no readable answer" if ok and record["score"].get("malformed") else (agent.get("exception") if ok else None),
                                  error=None if ok or skipped else api_error(record.get("api_error")),
                                  detail=None if skipped else trial_detail(record, truths.get(record["id"], case["truth"]),
                                                                           case["household"]["members"], trajectory))
                    counts["trials"] += 1
            counts["runs"] += 1
        exp.save()
        counts["experiments"] += 1
    return counts
