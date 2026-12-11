# SignalProspect

SignalProspect helps sales teams find prospects and decide who to contact next by tracking public signals like project announcements and tenders.

SignalProspect turns a product description and a target customer into a ranked B2B prospect shortlist. Each qualified person comes with public sources, a reason they fit, and a concrete question you can ask them. When a project or initiative matters, the shortlist shows what the source establishes and what you still need to find out.

[Quickstart](#quickstart) · [Research workflow](#research-workflow) · [Field test](#field-test) · [Weekly lists](#weekly-lists) · [Local workspace](#local-workspace)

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

## Weekly lists

Create a saved list to track newly qualified contacts, people who still need review, and project milestones. Each weekly run searches the target market for new leads and checks previously tracked projects for updates. The default schedule is Monday at 09:00 in the list's time zone.

```sh
signalprospect list create --name "Malaysia hotel lighting" --product "Architectural lighting for hotels" --target "Lighting designers at hospitality design firms in Malaysia" --timezone Asia/Kuala_Lumpur
signalprospect list tick
signalprospect list show LIST_ID
```

Replace `LIST_ID` with the ID printed by `list create`. Set your scheduler to run `signalprospect list tick` regularly so it can process due lists.

On Windows, run the included installer from the checkout in your signed-in account. Use the Python executable from the environment where you installed SignalProspect.

```powershell
.\scripts\weekly-lists.ps1 -Python .\.venv\Scripts\python.exe
```

The Windows task checks for due lists every 15 minutes and at sign-in. Each list keeps its own time zone and weekly slot. A missed week is caught up on the next available tick, with a two-day overlap in the discovery window. Failed updates retain their cursor for retry. Live searches require an available computer, a signed-in Windows session and Codex access. Use `signalprospect list ls` to see schedules, or `list show LIST_ID --json` to inspect source links, research coverage and earlier changes.

### Two-week offline demo

The [first week](examples/malaysia-lighting/week-1.json) and [second week](examples/malaysia-lighting/week-2.json) use fictional people, projects, and `.example` sources. Use a fresh demo database and replace `LIST_ID` with the new simulation list ID.

```sh
signalprospect list create --name "Malaysia hotel lighting demo" --product "Architectural lighting for hotels" --target "Lighting designers at hospitality design firms in Malaysia" --timezone Asia/Kuala_Lumpur --simulation --at 2026-11-29T01:00:00Z --db weekly-demo.sqlite3
signalprospect list update LIST_ID --observations examples/malaysia-lighting/week-1.json --at 2026-11-30T01:00:00Z --db weekly-demo.sqlite3
signalprospect list update LIST_ID --observations examples/malaysia-lighting/week-2.json --at 2026-12-07T01:00:00Z --db weekly-demo.sqlite3
signalprospect list show LIST_ID --db weekly-demo.sqlite3
```

Week 1 records Nur Aina Rahman and the announced Teluk Meranti Hotel renovation. Week 2 adds Farid Lim as a qualified contact and Maya Teoh for review. It links Nur Aina's existing record to the new Laman Suri Suites project, supported by a second source. Teluk Meranti moves to an open lighting tender. A trade publication's republication of the first week's announcement contributes no new milestone.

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
