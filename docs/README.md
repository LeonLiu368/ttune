# Documentation

## Guides

| Guide | Read it to |
|---|---|
| [architecture.md](architecture.md) | Understand the whole pipeline: rules, households, paperwork, tasks, the reward, splits, evaluation and training |
| [commands.md](commands.md) | Find the command for a job, and what to install for it |
| [workflows.md](workflows.md) | Run the GitHub Actions workflows, set their secrets, and follow the privacy rules |
| [../ROADMAP.md](../ROADMAP.md) | See what's done, in progress and next, and every finding so far |

## Package and data guides

| Guide | Covers |
|---|---|
| [data/README.md](../data/README.md) | Sources, parsed rows, the PolicyEngine checks and the scraper |
| [data/households/README.md](../data/households/README.md) | The ID and OOD household sets |
| [data/documents/README.md](../data/documents/README.md) | Document packets, distractors, gaps and the truth that follows them |
| [tasks/README.md](../tasks/README.md) | The Harbor tasks, the reward-hack audit and the splits |
| [evals/README.md](../evals/README.md) | One-reply evaluation, scoring and comparisons |
| [evals-viewer](https://github.com/LeonLiu368/evals-viewer) | Where the results are published, one experiment per pull request; `python -m harbortask experiments` writes them |
| [sft/README.md](../sft/README.md) | The SFT data, the Colab notebook and the teacher route |

## Research notes

These are the notes written while choosing and designing the project. They record the thinking at the time; the guides above describe what was built.

| Note | Topic |
|---|---|
| [01-niche-exploration.md](01-niche-exploration.md) | How the idea evolved, and the directions passed over |
| [02-realistic-environments.md](02-realistic-environments.md) | Eight candidate domains with realistic, CPU-only environments |
| [03-trends-2026.md](03-trends-2026.md) | 2026 trends in RL environments |
| [04-benefits-eligibility-plan.md](04-benefits-eligibility-plan.md) | The original plan for the benefits environment |
| [05-skills.md](05-skills.md) | The Claude Code skills used in this repo |
| [06-research-report.md](06-research-report.md) | Earlier work, gaps, goals and methods |
