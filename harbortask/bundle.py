"""Export ttune's tasks and eval runs as an evals-viewer bundle (`python -m harbortask bundle`).

evals-viewer (github.com/LeonLiu368/evals-viewer) shows experiments, tasks with their files, runs, and every trial.
This writes:

- the 400 holdout tasks as Harbor tasks: their files as harbortask builds them (the PDFs under Documents), facets to
  filter on (split, shift family, twists, distractors and gaps, state, PolicyEngine's answer), and an overview of
  the household, its issues and the right answers;
- every run in evals/results/ in the experiment evals/experiments.json gives it (or one by kind): one trial per
  household, scored with the evals scorer so all experiments compare, plus each trial's agent turns (agent runs)
  or reply (one-reply runs) and a table of the answer against PolicyEngine's.

Only the holdout goes in: train and validation answers are secret, and a bundle is published as it is.
"""

from __future__ import annotations

import gzip
import json
import tempfile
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


def ttune_group(path: str) -> str:
    from evals_viewer.harbor import harbor_group

    return "Documents" if path.startswith("environment/case/") else harbor_group(path)


def dollars(value, unit: str) -> str:
    return "amount unknown" if value is None else f"${value:,.0f}{unit}"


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

def task_facets(row: dict, split: str) -> dict:
    h, truth = row["household"], row["truth"]
    issues = row["packet"]["issues"]
    return {
        "split": split, "family": FAMILIES.get(h.get("shift") or "none", h.get("shift")), "twists": h.get("twists") or [],
        "issues": sorted({ISSUES.get(i["kind"], i["kind"]) for i in issues}) or ["clean packet"],
        "state": h["state"], "people": str(len(h["members"])),
        "snap": yes_no(truth["snap"]["eligible"]), "eitc": yes_no(truth["eitc"]["eligible"]),
    }


FACETS = [{"key": "split", "label": "Split"}, {"key": "family", "label": "Family"},
          {"key": "twists", "label": "Twists", "multi": True}, {"key": "issues", "label": "Distractors and gaps", "multi": True},
          {"key": "state", "label": "State"}, {"key": "people", "label": "People"},
          {"key": "snap", "label": "SNAP answer"}, {"key": "eitc", "label": "EITC answer"}]


def task_overview(row: dict) -> list[dict]:
    h, truth = row["household"], row["truth"]
    names = {m["id"]: m.get("name", m["id"]) for m in h["members"]}
    members = [[f"{m.get('name', m['id'])}", f"{m['age']}, {m['relationship']}" + (", pregnant" if m.get("pregnant") else "")
                + (", disabled" if m.get("disabled") else "") + (", student" if m.get("student") else "")
                + ("" if m.get("citizenship", "citizen") == "citizen" else f", {m['citizenship']}")] for m in h["members"]]
    who = lambda ids: ", ".join(names.get(i, i) for i in ids) or "nobody"  # noqa: E731
    answers = [["SNAP", yes_no(truth["snap"]["eligible"]) + (f", {dollars(truth['snap']['monthly_benefit'], '/mo')}" if truth["snap"]["eligible"] is True else "")],
               ["EITC", yes_no(truth["eitc"]["eligible"]) + (f", {dollars(truth['eitc']['annual_amount'], '/yr')}" if truth["eitc"]["eligible"] is True else "")],
               ["Medicaid", who(truth["medicaid"]["eligible_members"]) + (f" (unknown: {who(truth['medicaid']['unknown_members'])})" if truth["medicaid"].get("unknown_members") else "")],
               ["WIC", who(truth["wic"]["eligible_members"]) + (f" (unknown: {who(truth['wic']['unknown_members'])})" if truth["wic"].get("unknown_members") else "")]]
    edge = h.get("edge")
    return [
        {"kind": "kv", "title": "Household", "items": [["case", row["id"]], ["state", h["state"]],
                                                     ["family", FAMILIES.get(h.get("shift") or "none", h.get("shift"))],
                                                     *([["twists", ", ".join(h["twists"])]] if h.get("twists") else []),
                                                     *([["threshold edge", f"{edge['program'].upper()}: income {edge['offset']:+.2%} from the cutoff"]] if isinstance(edge, dict) else [])]},
        {"kind": "kv", "title": "Members", "items": members},
        {"kind": "list", "title": "Distractors and gaps",
         "items": [f"{ISSUES.get(i['kind'], i['kind'])}: {i.get('detail') or ''}" for i in row["packet"]["issues"]] or ["None: a clean packet."]},
        {"kind": "kv", "title": "PolicyEngine's answer", "items": answers},
        {"kind": "list", "title": "Missing information to flag",
         "items": [m if isinstance(m, str) else m.get("document", json.dumps(m)) for m in truth.get("missing_information", [])] or ["Nothing."]},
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


def export(out: Path, results_dir: Path = RESULTS_DIR, task_limit: int | None = None) -> dict:
    from evals_viewer.bundle import Bundle, status_of

    bundle = Bundle(out, title="ttune", description="Public-benefits eligibility tasks (SNAP, EITC, Medicaid, WIC) from a household's "
                    "paperwork, graded against PolicyEngine. The 400 holdout tasks: 200 typical (ID) and 200 unusual (OOD) households.")
    bundle.set_facets(FACETS)
    bundle.add_link("ttune on GitHub", "https://github.com/LeonLiu368/ttune")
    reg = registry()
    for exp_id, e in reg["experiments"].items():
        bundle.add_experiment(exp_id, title=e.get("title"), description=e.get("description"))

    rows = {s: holdout_rows(split) for s, split in SPLITS.items()}
    documents = {r["id"]: r for s in rows for r in rows[s]}
    with tempfile.TemporaryDirectory() as tmp:
        for set_, split in SPLITS.items():
            for row in rows[set_][:task_limit]:
                task_dir = build.build(row, Path(tmp))
                bundle.add_task(task_dir.name, category="harbor", title=row["id"], summary=task_summary(row),
                                facets=task_facets(row, split), overview=task_overview(row), files_from=task_dir,
                                groups=ttune_group, default_file="instruction.md")
    listed = {run: exp for exp, e in reg["experiments"].items() for run in e.get("runs", [])}
    counts = {"tasks": sum(1 for _ in (out / "tasks").glob("*/task.json")), "runs": 0, "trials": 0}
    for run_dir in run_dirs(results_dir):
        summary = json.loads((run_dir / "summary.json").read_text())
        exp = listed.get(run_dir.name) or default_experiment(summary)
        if exp not in {e["id"] for e in bundle.meta["experiments"]}:
            bundle.add_experiment(exp)
        rid = run_dir.name
        created = f"{rid[0:4]}-{rid[4:6]}-{rid[6:8]}T{rid[9:11]}:{rid[11:13]}:00+00:00"
        model = (summary.get("model") or rid).replace("local/", "")
        info = summary.get("model_info") or {}
        report = (run_dir / "comparison.md").read_text() if (run_dir / "comparison.md").is_file() else None
        bundle.add_run(rid, experiment=exp, label=model,
                       model=summary.get("model"), agent=(summary.get("harness") or {}).get("agent") or "one reply",
                       created=created, note=reg["notes"].get(rid),
                       settings={k: v for k, v in {"max_tokens": summary.get("max_tokens"), "parameters": info.get("parameters"),
                                                   "repo": info.get("repo"), "prompt_version": summary.get("prompt_version")}.items() if v},
                       cost_usd=sum((s.get("cost_usd") or 0) for s in summary.get("sets", {}).values()) or None, report=report)
        trajectories = run_dir / "trajectories"
        for set_ in SPLITS:
            path = run_dir / f"{set_}.jsonl"
            if not path.is_file():
                continue
            truths = load_truths(run_dir, set_, documents)
            for line in path.open():
                record = json.loads(line)
                case = documents.get(record["id"])
                if case is None or not bundle.has_task(build.task_id(record["id"])):
                    continue
                task = build.task_id(record["id"])
                tpath = trajectories / f"{task}.json.gz"
                trajectory = json.loads(gzip.decompress(tpath.read_bytes())) if tpath.is_file() else None
                ok = record["status"] == "ok"
                skipped = not ok and "not run" in (record.get("api_error") or "")
                agent = record.get("agent") or {}
                usage = record.get("usage") or {}
                bundle.add_trial(rid, task, trial_id=task,
                                 status="skipped" if skipped else status_of(record["score"]["reward"] if ok else None, error=not ok),
                                 reward=record["score"]["reward"] if ok else None,
                                 scores={k: v for k, v in {"eligibility": record["score"]["eligibility"] if ok else None,
                                                           "amount": record["score"].get("amount") if ok else None,
                                                           "task_reward": (record.get("task_score") or {}).get("reward"),
                                                           "missing_info": (record.get("task_score") or {}).get("missing_info")}.items() if v is not None} or None,
                                 turns=agent.get("turns"), seconds=agent.get("seconds"),
                                 tokens={"input": usage.get("prompt_tokens") or 0, "output": usage.get("completion_tokens") or 0} if usage else None,
                                 note="malformed" if ok and record["score"].get("malformed") else (agent.get("exception") if ok else None),
                                 error=None if ok or skipped else (record.get("api_error") or "error")[:200],
                                 detail=None if skipped else trial_detail(record, truths.get(record["id"], case["truth"]),
                                                                          case["household"]["members"], trajectory))
                counts["trials"] += 1
        counts["runs"] += 1
    bundle.save()
    return counts
