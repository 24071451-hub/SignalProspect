# SignalProspect

SignalProspect turns a product description and a target customer into a ranked B2B prospect shortlist. Each qualified person comes with public sources, a reason they fit, and a concrete question you can ask them. When a project or initiative matters, the shortlist shows what the source establishes and what you still need to find out.

[Quickstart](#quickstart) · [Research workflow](#research-workflow) · [Field test](#field-test) · [Local workspace](#local-workspace)

![Fictional CLI example showing a lighting designer, supporting sources, an unknown buying role, and a question to ask next.](docs/signalprospect-demo.png)

## Quickstart

Use Python 3.12+ and a signed-in Codex CLI with web search available. [Codex CLI guide](https://learn.chatgpt.com/docs/codex/cli)

Clone the repository and install it in an activated virtual environment. The final command starts a live search.

```sh
git clone https://github.com/24071451-hub/SignalProspect.git
cd SignalProspect
python -m pip install -e .
signalprospect find --product "Architectural lighting for hotels" --target "Lighting designers at hospitality design firms in Malaysia" --limit 5
```

Replace `RUN_ID` with the ID printed by `find`.

```sh
signalprospect show RUN_ID
signalprospect export RUN_ID --output prospects.csv
```

Add `--profile-only` to `find` to pause at the initial shortlist. Review it with `show RUN_ID`, then run `signalprospect refine RUN_ID` to act on the saved recommendation. If SignalProspect asks you to clarify the target, use `signalprospect refine RUN_ID --answer "..."`.

## Research workflow

1. **Find people who fit the brief.** The first pass checks current roles and relevant company facts against your requirements and preferences. The initial shortlist is saved as a baseline.
2. **Decide whether more research could change the shortlist.** Follow-up can resolve a specific question about eligibility, priority, or whom to contact. If the target requires an active project, the search can start with public events across the target market and trace them to the company, the responsible team, and someone whose current role can be verified. Each run saves at most one follow-up.
3. **Inspect the evidence and export.** The default shortlist and CSV contain named, qualified prospects up to your requested limit. Use `show RUN_ID --all` to inspect the wider pool, including firms with no confirmed person. Use `show RUN_ID --baseline` to compare the original list after refinement. `show RUN_ID --json` gives you the saved decision, research timings, search counts, and rank changes.

| Product | Target | What to verify |
| --- | --- | --- |
| Architectural lighting | Specifiers at design firms working on hotel renovations | Project credits and team biographies can link a designer to the work. Later milestones can reveal whether the project is still active. |
| Tax research subscriptions | Tax practice leads who work on cross-border transactions | Practice leadership and publications can establish role and subject-matter fit. |

## Field test

A search for U.S. academic library staff who manage in-house digitization of fragile books or oversized materials found four qualifying names in 116 seconds. The 118-second follow-up kept the same four people in the same order. It clarified one lab’s existing capture equipment and surfaced a Harvard imaging librarian for review. Her staff page confirms her title and department. Who selects equipment remains open. [Illinois digitization lab](https://www.library.illinois.edu/preservation/digitization-services/digitization-lab/) · [Harvard staff listing](https://library.harvard.edu/staff/marissa-kings-garwig)

## Local workspace

Runs, candidates, and evidence are stored in SQLite at `~/.signalprospect/research.sqlite3`. Set `SIGNALPROSPECT_DB` or pass `--db PATH` to use a different file. Research calls send the search brief and relevant run context to Codex and use the signed-in account’s usage limits. Set `SIGNALPROSPECT_MODEL` to select a web-search-capable model available to your account.

Create a local admin account once, then start the workspace.

```sh
signalprospect admin --create-user
signalprospect admin
```

Open [Django Admin](http://127.0.0.1:8000/admin/) while the server is running.

## Development

Run the offline test suite after installing the package and pytest.

```sh
python -m pip install -e . pytest
python -m pytest
```

## License and credits

SignalProspect is licensed under [Apache 2.0](LICENSE). The original prototype was based on [OpenOutFind](https://github.com/eracle/OpenOutFind). SignalProspect v0.2.0 is a standalone Python application for public-source research and evidence-backed shortlisting. [Attribution notice](NOTICE)
