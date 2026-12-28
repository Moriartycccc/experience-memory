# Experience Memory

[![Tests](https://github.com/Moriartycccc/experience-memory/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/Moriartycccc/experience-memory/actions/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab)](https://www.python.org/)
[![MIT](https://img.shields.io/badge/License-MIT-26734d)](LICENSE)
　[简体中文](README.md) · English

**Help an AI assistant remember a correction and recognize when it applies.**

Experience Memory is a local-first Python and SQLite prototype. It stores explicit preferences, procedures supported by checks, and tentative hypotheses separately. A host can request a small amount of relevant context at the start of a task. Codex integration is optional.

## v0.13 · Learning from experience

The optional local language model reads individual user statements, selects evidence by fragment number and checks each summary in a separate pass. It compares similar situations and keeps tentative links apart from confirmed instructions. Generated text cannot issue commands or count as independent evidence. Open the local dashboard to see the sources, correct summaries and manage their use.

See [runtime and privacy notes](design/15-reflection.md) before enabling this feature. On supported Windows systems with an NVIDIA GPU, **python em.py model setup** downloads and verifies roughly 2.6 GB of pinned assets and enables background processing of eligible new messages through the installed learning hooks. This expands local plaintext storage. Run **python em.py relearn** for a deliberate backfill of the already imported library. **python em.py model off** stops new inference. **python em.py cards** lists the summaries. The core workflow below remains model-free.

## Try it offline

With Git and Python 3.11 or later installed, run the following commands. After cloning, the demo needs no network, third-party packages, model weights, or API keys.

~~~sh
git clone https://github.com/Moriartycccc/experience-memory.git
cd experience-memory
python em.py demo
~~~

The demo runs 22 CLI calls against a temporary database and removes it on exit. The CLI currently prints Chinese messages. Here is what to look for.

| Observation | What changes |
|---|---|
| A CSV identifier reads back as `7` instead of `007` | The importer tries a text column and checks the result. |
| Repeated checks succeed on the same document | They still count as one source. |
| A second independent document passes | A fresh process can reuse the procedure. It preserves `00042`. |
| The next column contains monetary amounts | The identifier rule stays out of the way. |
| An upstream conversion already discarded the zeros | A failed check suspends the procedure for review. |

The [example importer](learning/persistence_demo.py) implements both strategies in code. It selects a known handler from memory. It never executes stored text. For a real integration, see the [Git archive verifier](learning/release.py).

## Review memory locally

In v0.12, run `python em.py open` or double-click **Open-Memory.cmd** on Windows. The local dashboard shows current requirements and methods separately from historical excerpts. Inspect sources, preview a prompt, correct a preference, or temporarily mute a record. The interface is in Chinese. The example screenshot uses synthetic data.

[![A local memory entry and its source](design/desk.png)](design/14-desk.md)

The dashboard uses a temporary loopback server. It closes on explicit exit or after 15 minutes of inactivity. Keep the temporary URL private. No external assets are loaded.

## Save and correct a preference

Use a separate workspace for experiments. The examples below use explicit, task-scoped statements.

~~~sh
python em.py --workspace practice remember minutes "List decisions before action items."
python em.py --workspace practice show minutes
python em.py --workspace practice correct minutes "Start with open questions." --revision 1
python em.py --workspace practice show minutes
~~~

Use the revision printed by `show`. The example assumes a fresh workspace. An outdated revision cannot replace a newer instruction.

| Command | Purpose |
|---|---|
| `python em.py --help` | List commands and options. |
| `python em.py --workspace practice status` | Check the local store. |
| `python em.py --workspace practice pause minutes --revision 2` | Stop using the current instruction. Use `correct` with the new revision to reactivate it. |
| `python em.py --workspace practice forget SOURCE_ID --confirm` | Irreversibly erase a source and invalidate dependent conclusions. |

Keep the source ID printed when saving. A correction supersedes a prior version. Forgetting the newer source does not reactivate older instructions. To keep a statement out of shell history, omit its text argument and supply it on standard input.

## What enters the next task?

- An explicit user requirement can apply immediately. A one-turn override does not rewrite it.
- A procedure needs matching goal, artifact and environment, plus successful checks from two independently identified episodes. The host is responsible for valid checks and stable source IDs.
- Ordinary execution excludes tentative hypotheses. The default context budget is three items and 1,200 characters, with oversized entries skipped intact.

The [JSON interface](learning/context.py) reads a single request from standard input. For example, after the exercise above, pass the following JSON to `python -m learning.context read --workspace practice`.

~~~json
{"task":"minutes","mode":"execute","limit":3,"budget":1200}
~~~

## Automatic learning with Codex

The opt-in hooks learn from supported Chinese preference statements and selected checks after installation and trust review. Cloning the repository or running the demo does not enable collection.

- `python em.py install` configures the current project. `python em.py daily` configures a user hook for the [supported Windows directories](learning/daily.py).
- Review both UserPromptSubmit and PostToolUse in [Codex hooks](https://developers.openai.com/codex/hooks/). Re-run the installer when upgrading v0.10. Pass `--read-only` for the old behavior.
- Inspect automatic records with `python em.py memories`. Pause with `python em.py learning off` and resume with `python em.py learning on`. The default hook workspace is `experience-memory`, separate from the practice workspace.
- Supported checks include simple unittest and pytest commands and the project archive verifier. Repeated tests in one session are one source. This is a limited heuristic, not proof that a particular edit fixed a bug.
- Optional history import is separate. `python em.py history` previews counts. `python em.py history --apply` stores selected past user messages from active and archived Codex sessions. Install zstandard to read compressed files. Use `python em.py find "query"` to search local history.

## Storage and privacy

Automatic learning saves matching preferences, selected user excerpts, check outcomes and opaque turn markers locally. History import can store ordinary user messages too. SQLite files under `private/` are **plaintext**. Filtering is imperfect. Use separate directories for different users. Pause before sensitive tasks.

Free-form memories are referenced by ID. Material an assistant reads may be sent to its configured provider. Commands never gain authorization from memory. To erase an automatic decision, use `python em.py forget-auto REVISION --confirm`. For an excerpt use `python em.py forget-source ID --confirm`. Check identifiers first. This does not delete original transcripts, backups or material already sent to another service.

## Development

Run `python -B -m unittest discover`. CI covers Windows and Ubuntu on Python 3.11 and 3.12. Optional checks skip when their dependencies are absent. Most [design notes](design/10-context.md), [experimental results](design/09-decisions.md) and [contribution guidelines](CONTRIBUTING.md) are in Chinese. Please use synthetic examples in bug reports.

## License

[MIT](LICENSE) © 2026 Moriartycccc. Third-party dependencies and optional models retain their own licenses.
