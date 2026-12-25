---
title: Help → Connect AI Assistant
group: Help
summary: Let Claude or another AI assistant create, analyse and check projects.
see_also: help.verify_calculations, options.solver, file.run_batch, file.export_report
order: 1997
---

An assistant that speaks the *Model Context Protocol* (Claude Desktop, Claude Code,
VS Code, Cursor and others) can work with OpenSees Studio: you ask in your own words
and it builds the model, solves it, reads the results and writes the report. This
window gives you the text that connects it. It is done once per assistant.

# How to connect it
1. Choose the **Assistant**.
2. Choose the **Project folder**. It is the only folder it can read and write in, so
   a folder of its own is better than all your documents.
3. Tick **Read only** if it should open, solve and check projects but save and
   export nothing.
4. Press **Copy** and paste the text where the window says. Then restart the
   assistant.

If the assistant's file already has other servers, do not replace them: add the
`opensees-studio` entry next to them.

# What you can ask
- *"Create a three-storey steel building, bays of 6 m, dead load 4 kN/m² and live
  load 2 kN/m², with the earthquake of the RNC-07, and tell me which members fail."*
- *"Open warehouse.osmodel, run all the cases and give me the reactions of the
  governing combination."*
- *"Change the columns that fail to the next W12 and check again."*
- *"Export the calculation report in Spanish."*

It knows the units of the project and the tools it has: buildings, warehouses, nodes,
members, sections, loads, code combinations, Check Model, analysis, result tables,
steel and concrete checks, quantities, and export to HTML, XLSX, ODS, OpenSeesPy, S2K
and IFC.

# What it cannot do
- Leave the folder, or replace a file without saying so in the call.
- Run the custom Python blocks of a project, or write them.
- Change the window you have open. It works on the **file**: save here before you ask
  for a change, and open the file again when it has saved.

# Before you use its results
What the assistant reads (names, geometry, loads, results) goes to the company that
runs it, under the terms of your account there. For a confidential project, ask first
or do not connect it.

An assistant can misread a load or assume a support. Open the model, look at what it
assumed and review it as you would review anybody else's calculation: the engineer of
record is still responsible.

# If it does not appear
- Quit the assistant completely, not only its window, and open it again.
- If you moved OpenSees Studio to another folder or changed version, copy the text
  again: it holds the path of the program.
- "There is no solver": install it in Options → Solver.

To drive the program from a script instead, see the
[Python API](https://github.com/marcel1983/opensees-studio/blob/main/docs/api.md).
