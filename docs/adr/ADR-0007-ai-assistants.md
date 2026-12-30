# ADR-0007: A public Python API, and an MCP server for AI assistants on top of it

| Field | Value |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-25 |

---

## 1. Context

The model could already be built from Python (`core`), but through the application's
own modules, which move between releases: nothing said which calls a script may rely
on. Commercial programs publish an API (SAP2000 and ETABS OAPI, OpenSTAAD), and STAAD
also has a server for AI assistants. Assistants agree on one way to be given tools, the
Model Context Protocol (MCP).

## 2. Decision

1. **One public module, `opensees_studio.api`.** What it exports is stable; the rest of
   the package is not. It is thin: `Model` wraps a `Project` and `AnalysisRun` the
   results, and each method calls the service the menu command calls, so a script and
   the window give the same numbers. An edit succeeds whole or leaves the model as it
   was. `docs/api.md` is generated from its docstrings (`tools/api_docs.py`), and a
   test fails when it is out of date.
2. **The server is that API with limits, `opensees_studio.assistant`.** One tool per
   method of `session.Session`; `server` only registers them. It uses the official
   `mcp` package, an extra (`assistant`) that the desktop install includes.
3. **Standard input and output, no network.** The assistant starts the program and
   talks to it through its pipes. Nothing listens on a port, so there is no
   authentication to get wrong, and closing the assistant ends it. The desktop bundle
   needs nothing else installed: the executable is its own server with `--assistant`.
4. **It works on files, not on the open window.** Two writers on one document in
   memory would need locking, a merge of the undo stacks and an answer to who is
   right. The file already has rules for that: `save` refuses when the file changed
   since it was read.
5. **Limits that hold whatever the assistant asks**, because what it reads (a project
   somebody sent, a web page) can carry instructions:
   - it reads and writes only inside the folder the user chose, links resolved;
   - nothing is overwritten unless the call says so;
   - custom Python blocks are never run nor written, and ground motion records, which
     name a file to read, are not written;
   - with `--read-only` the tools that write files are not offered at all.
6. **The analysis is the same child process** as everywhere
   (`services.analysis_child`). A long run answers `running` before the client's time
   runs out, and `analysis_status` waits for it or cancels it.
7. **Nothing edits another program's settings.** Help → Connect AI Assistant writes the
   text and the user pastes it.

## 3. Consequences

- A change to a method of `api` is a change for somebody's script: keep the name and
  the meaning, or say so in the CHANGELOG.
- The descriptions of the tools are read by a model, not by a person: units, axes and
  the order of work go in them, and every tool costs room in its context. Prefer a
  better tool to one more.
- What the assistant reads goes to its provider. The window and its help page say it.
- Driving the open window live (selection, camera, undo) is out of scope.
