---
title: Analyze → Run All Cases
group: Analyze
summary: Run every analysis case of the model, several at a time when that is faster.
see_also: analyze.run, analyze.run_selected, analyze.results_database
order: 1530
---

The batch door: every case defined in Analyze → Cases runs outside the window,
and each one lands in the results database as its own run, in the order they are
listed. Log lines stream to the Console as they do for a single run.

# Several cases at a time
When the run is long enough to gain from it, the cases are solved at the same
time, each in a process of its own. **Options → Solver → Cases at a time** says
how many: *Automatic* takes the physical cores of the processor less one, and
fewer when the free memory would not hold that many copies of the model. The
longest cases start first.

The results are the same as one after another. Every case builds its own model
and runs its own preloads, so none depends on another; each writes in a folder
of its own, and the files are moved to the results, whole, only when it has
finished. Cases run one after another when the run is short, or when the project
has custom Python blocks enabled (Define → Custom OpenSees Commands), since those
may write to files the cases would share.

# While it runs
The right of the status bar shows which case is running and how many the run
has (*Running 'Dead' (2 of 5)*) with a progress bar for the steps of that case,
or, with several at a time, how many have finished (*Running 12 cases, 3 at a
time (4 finished)*) with a bar for the whole run. **Cancel** stops every process
of the run. The project is not touched, and the
results of a cancelled run are discarded, those of the cases that had finished
included. The window stays usable meanwhile, so you can look at the model.

A static case that has no load (every pattern empty), or that is the same as
another case once its empty patterns are left out, is not run: the Console
names it, and the combinations read the case it equals (Define → Load
Combinations explains which). Run it by itself from
Analyze → Run or **Run Selected Cases** if you want its zero results.

# After it
Every case that was solved stays in the **Case** list of the View toolbar,
whatever its kind: static, modal, response spectrum, pushover, transient or
influence line. Choosing one points the Results and Reactions panels, the Display
commands and the open view at it. A view that cannot show that kind of case says
so in one line. A model change drops the results of every case, as it does for a
single run.

Use it before a report, or after changing something that invalidates every case
(a section, a material, the mass source). To run only some of them, use
**Run Selected Cases**.
