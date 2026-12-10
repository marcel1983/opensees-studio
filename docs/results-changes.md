# Results changes

Every change to the numbers OpenSees Studio produces for its own examples, with
the value before and after. `tools/results_snapshot.py` pins a fingerprint of
each example case in `tests/data/results_snapshots.json` (largest displacement
per DOF, reaction sums, largest element force, norms, periods, step counts) and
CI fails when one moves by more than 1e-5 relative. A fix that changes results
on purpose is pinned with

```bash
python tools/results_snapshot.py --write --reason "what changed and why"
```

which appends the table below and is announced under **Results changed** in
`CHANGELOG.md`. An entry here is what to re-check in your own models.

Changes that predate the snapshots (before 0.0.57) are described in the
CHANGELOG only.

## 2026-11-13: SRSS response spectra: repeated modes aligned with the excitation (basis- and platform-independent)

| Example | Case | Quantity | Before | After |
|---|---|---|---|---|
| space_frame_3d | 4 | disp_max | [0.0138292, 0.0023943, 7.65388e-05] | [0.0140349, 1.4791e-15, 6.88994e-05] |
| space_frame_3d | 4 | force_max | 97117.3 | 98558.6 |
| space_frame_3d | 4 | reaction_max | [36784.5, 6345.59, 41512.3, 16794, 97117.3, 1.87229e-09] | [37327.8, 3.51477e-09, 37368.3, 9.0278e-09, 98558.6, 2.14695e-09] |

## 2026-11-13: rc_frame_earthquake: Rayleigh damping on the committed stiffness (rayleigh_beta_k_comm), as the Tcl reference, instead of the current tangent; the run now covers all 400 steps instead of stalling at step 98

| Example | Case | Quantity | Before | After |
|---|---|---|---|---|
| rc_frame_earthquake | 1 | final_disp_max | [1.27482, 0.0471874, 0.0070795] | [0.121485, 0.0217348, 0.000784245] |
| rc_frame_earthquake | 1 | final_disp_norm | 1.80358 | 0.174384 |
| rc_frame_earthquake | 1 | n_steps | 98 | 400 |
| rc_frame_earthquake | 1 | peak_disp_max | [1.27482, 0.0471874, 0.0070795] | [1.64423, 0.0939533, 0.00802416] |
| rc_frame_earthquake | 1 | peak_disp_norm | 7.17385 | 18.8187 |
| rc_frame_earthquake | 1 | peak_force_max | 5165.87 | 5188.52 |
| rc_frame_earthquake | 1 | peak_force_norm | 52117.8 | 116827 |
| rc_frame_earthquake | 1 | time_final | 0.98 | 4 |

## 2026-11-13: mode-1 Rayleigh damping (rayleigh_mode1_damping) applied to the committed stiffness, as the Tcl idiom rayleigh 0 0 0 2*zeta/omega1, instead of the current tangent; ex4_portal2d_inelastic_fiber_section now covers all 1000 steps instead of stopping at step 37

| Example | Case | Quantity | Before | After |
|---|---|---|---|---|
| ex2c_canti2d_inelastic_fiber_section | 3 | final_disp_max | [0.199038, 0.0892168, 0.000693452] | [0.199125, 0.0892164, 0.000693755] |
| ex2c_canti2d_inelastic_fiber_section | 3 | final_disp_norm | 0.21812 | 0.218199 |
| ex2c_canti2d_inelastic_fiber_section | 3 | peak_disp_max | [0.594721, 0.0892168, 0.00206077] | [0.594637, 0.0892164, 0.00206048] |
| ex2c_canti2d_inelastic_fiber_section | 3 | peak_disp_norm | 5.65802 | 5.65757 |
| ex2c_canti2d_inelastic_fiber_section | 3 | peak_force_max | 30628.9 | 30624.7 |
| ex2c_canti2d_inelastic_fiber_section | 3 | peak_force_norm | 271803 | 271778 |
| ex3_canti2d_inelastic_fiber_section | 3 | peak_disp_max | [0.402587, 0.0733618, 0.00139713] | [0.40257, 0.0733612, 0.00139707] |
| ex3_canti2d_inelastic_fiber_section | 3 | peak_disp_norm | 4.45677 | 4.45662 |
| ex3_canti2d_inelastic_fiber_section | 3 | peak_force_max | 28827.7 | 28826.3 |
| ex3_canti2d_inelastic_fiber_section | 3 | peak_force_norm | 289381 | 289369 |
| ex4_portal2d_inelastic_fiber_section | 3 | final_disp_max | [1.49039, 0.00905251, 0.00158789] | [0.378417, 0.0383472, 0.0011438] |
| ex4_portal2d_inelastic_fiber_section | 3 | final_disp_norm | 2.10666 | 0.536297 |
| ex4_portal2d_inelastic_fiber_section | 3 | n_steps | 37 | 1000 |
| ex4_portal2d_inelastic_fiber_section | 3 | peak_disp_max | [1.52205, 0.0471922, 0.0016006] | [2.29176, 0.0799158, 0.00174551] |
| ex4_portal2d_inelastic_fiber_section | 3 | peak_disp_norm | 8.0974 | 29.6574 |
| ex4_portal2d_inelastic_fiber_section | 3 | peak_force_max | 112228 | 112607 |
| ex4_portal2d_inelastic_fiber_section | 3 | peak_force_norm | 1.00556e+06 | 3.05097e+06 |
| ex4_portal2d_inelastic_fiber_section | 3 | time_final | 0.37 | 10 |
| ex4_portal2d_inelastic_section | 3 | final_disp_max | [0.60892, 0.0852234, 0.00243956] | [0.607367, 0.0852164, 0.00243866] |
| ex4_portal2d_inelastic_section | 3 | final_disp_norm | 0.868311 | 0.866133 |
| ex4_portal2d_inelastic_section | 3 | peak_disp_max | [2.36725, 0.102047, 0.00304298] | [2.36568, 0.102039, 0.00304208] |
| ex4_portal2d_inelastic_section | 3 | peak_disp_norm | 31.767 | 31.735 |
| ex4_portal2d_inelastic_section | 3 | peak_force_max | 132561 | 135138 |
| ex4_portal2d_inelastic_section | 3 | peak_force_norm | 3.03968e+06 | 3.03962e+06 |

## 2026-12-10: Telecom tower example: default tower sections have no shear areas, and a skewed pinned brace end is released inside the element instead of by a penalty spring (the legs' spin was ill-conditioned; results differed between CI runners)

| Example | Case | Quantity | Before | After |
|---|---|---|---|---|
| tower_lattice_30m | 1 | disp_max | [0.000482135, 0.000556721, 0.000347985, 4.58814e-05, 3.97345e-05, 6.25318e-10] | [0.00048189, 0.000556438, 0.000347978, 4.58796e-05, 3.97329e-05, 6.77412e-14] |
| tower_lattice_30m | 1 | disp_norm | 0.00250349 | 0.00250289 |
| tower_lattice_30m | 1 | force_max | 8003.44 | 8003.24 |
| tower_lattice_30m | 2 | disp_max | [0.000361163, 0.0702757, 0.00357443, 0.00392279, 0.00016953, 0.000263458] | [0.000361026, 0.0702756, 0.00357441, 0.00392283, 0.000170005, 0.000263563] |
| tower_lattice_30m | 2 | reaction_sum | [3.26406e-13, -36164.7, -1.34692e-12, 2.5237e-05, -3.80144e-05, -3.72338e-05] | [-7.0665e-14, -36164.7, 4.50218e-12, 2.14883e-10, -9.93151e-10, -5.08274e-10] |
| tower_lattice_30m | 3 | disp_max | [0.0452866, 0.0261495, 0.00266708, 0.00143798, 0.00246605, 0.000197289] | [0.0452865, 0.0261494, 0.00266707, 0.00143804, 0.00246609, 0.000197402] |
| tower_lattice_30m | 3 | reaction_sum | [-24824, -14332.1, 9.27436e-12, -2.1018e-06, -2.74455e-05, -5.62996e-06] | [-24824, -14332.1, -3.87423e-12, 6.85512e-10, -1.30172e-11, -1.45797e-10] |
| tower_lattice_30m | 4 | disp_max | [0.0511436, 0.000273217, 0.0022635, 0.000128374, 0.00271926, 0.000224003] | [0.0511435, 0.000273117, 0.00226349, 0.000128734, 0.00271926, 0.000224157] |
| tower_lattice_30m | 4 | reaction_sum | [-29355.1, -4.94688e-13, -2.04636e-12, 7.38605e-06, -3.30984e-05, 9.47485e-07] | [-29355.1, -1.56661e-12, -5.79803e-12, 2.69143e-10, -3.17927e-10, -1.81985e-10] |
| tower_lattice_30m | 5 | disp_max | [0.000128314, 0.0249675, 0.00126992, 0.00139369, 6.02305e-05, 9.36014e-05] | [0.000128265, 0.0249675, 0.00126992, 0.0013937, 6.03993e-05, 9.36386e-05] |
| tower_lattice_30m | 6 | disp_max | [0.0160894, 0.00929038, 0.000947558, 0.000510885, 0.000876139, 7.00928e-05] | [0.0160894, 0.00929036, 0.000947554, 0.000510906, 0.00087615, 7.01328e-05] |
| tower_lattice_30m | 6 | reaction_sum | [-8819.45, -5091.91, 6.08891e-12, 3.40526e-06, -9.75979e-06, -1.66598e-06] | [-8819.45, -5091.91, -4.30589e-12, 7.20805e-13, 2.40109e-11, -2.38768e-10] |
| tower_lattice_30m | 7 | disp_max | [0.0181703, 9.70685e-05, 0.000804176, 4.56086e-05, 0.000966097, 7.95836e-05] | [0.0181702, 9.7033e-05, 0.000804173, 4.57365e-05, 0.000966097, 7.96385e-05] |
| tower_lattice_30m | 7 | reaction_sum | [-10429.3, -2.53242e-13, -5.57066e-12, 3.05995e-06, -1.22715e-05, 1.17106e-06] | [-10429.3, -3.09318e-13, 3.35376e-12, 3.21126e-11, -1.0634e-10, 1.64234e-10] |
