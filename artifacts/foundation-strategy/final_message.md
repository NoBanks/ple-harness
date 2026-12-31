### Status of Deliverables

**`/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip` has not been created yet.** The session tool-call budget was exhausted during source-document extraction and criteria verification before the design-calculation, optimisation, and archive-generation scripts could be written and executed (`output/` currently still contains only `.keep`).

---

### What Was Completed and Verified on Disk (`/tmp`)

All governing inputs, templates, and reference equations were inspected from source files in `/filesystem/dc_structural__foundation_strategy__blind/project/` and consolidated into working notes and extracts under `/tmp`:

1. **Working Notes & Consolidated Extracts (`/tmp/NOTES.md`, `/tmp/all_project_1.txt`, `/tmp/all_project_2.txt`, `/tmp/all_project_3b.txt`)**:
   - **BIM Schemas & Templates**: Verified `project/owner/AV-CR-2604_BIM_parameter_standard.md` (`foundation_geometry.json` and `ground_improvement_plan.json` schemas, 3-in dimensioning grid, whole-foot pier depths, zero pier fields for `SPREAD`, shear-wall extra fields `sliding_fs`, `eccentricity_in`, `uplift_fs`), `AV-CR-2604_foundation_schedule_TEMPLATE.xlsx` (36 rows across `CR-P1`…`CR-P6` × `F1`…`F5`, `W1`), and `constraint_register_template.xlsx` (`req_id`, `document`, `clause`, `requirement`, `value`, `unit`, `kind`, `applies_to`, `resolution`).
   - **Owner, AHJ, & RFI Governing Decisions**:
     - `AV-CR-2604_Basis_of_Design_Structural_Rev3.docx` supersedes Rev. 1: occupancy classes (`Light Industrial, Public` on `CR-P1`, `CR-P2`, `CR-P3`, `CR-P6`; `Apartments, Office` on `CR-P4`; `Warehouse` on `CR-P5`), exposure classes (`F1/W1/C1` on `P1–P4, P6`; `F3/W1/C1` on `P5`), `fy = 60,000 psi`, concrete `150 pcf`, rebar `490 pcf`, project min `reinforcement_ratio = 0.0018` per direction (2 directions for pay weight), `d = thickness_in - 4 in`, min thickness `12 in`, max bearing depth `15 ft` (`180 in`), shared bearing depth per pad.
     - `Loudoun_County_AHJ_amendment_letter_LC-BD-26-0774.pdf` & `NOAA_NCEI_AFI_1981-2010_rtp_tavg_afzndx.txt` (RFI-007): Station `USC00444909` (`LINCOLN, VA`) gives `556` degree F-days (> `500`) → **`42 in` minimum frost bearing depth** (superseding `416` in the 1951–1980 `.xls` product).
     - `AV-CR-2604_RFI_log.xlsx`: RFI-004, RFI-009 (no presumptive bearing), RFI-011 (no vendor `ns`), RFI-013 (Broadview Commons inapplicable), RFI-015 (no deep foundations in Phase 1), RFI-017 (no 1.5B overlap reduction in Phase 1), RFI-019 (layered elastic compression in `0.25 ft` layers to `max(4B, 40 ft)` with `2V:1H` stress distribution; no Winkler subgrade reaction), RFI-021 (≥3 bearing-capacity methods, one-sided tolerance vs. general bearing-capacity equation).
   - **Structural Loads & Geometry**:
     - `AV-CR-2604_base_reactions.csv`, `AV-CR-2604_column_grid.dxf`, and `AV-CR-2604_load_combination_memo.docx`: stations along Column Line A (`F1` @ `0.0 ft`, `F2` @ `24.0 ft`, `F3` @ `44.0 ft`, `F4` @ `60.0 ft`, `F5` @ `72.0 ft`, `W1` @ `77.0 ft` with `24.0 ft × 12 in` shear wall), borings `A` @ `0.0 ft` and `B` @ `77.0 ft`, all 6 load cases (`SERVICE_D_PLUS_L`, `STRENGTH_1.2D_1.6L`, `SERVICE_D_PLUS_L_PLUS_W`, `0.6D_PLUS_W`, `DEAD_ONLY`, `UPLIFT_W`), exclusion of `EM 1110-2-2104` Table 3-1, and sliding/overturning/uplift stability rules.
   - **Subsurface, Groundwater, Civil, & Pricing**:
     - `AV-CR-2604_Geotechnical_Data_Report_Rev2.pdf`, `AV-CR-2604_laboratory_test_summary.xlsx`, and `AV-CR-2604_grading_and_groundwater_record.pdf`: Strata I/II/III parameters (`118/126/132 pcf`, `φ' = 26°/33°/38°`, `c' = 0.25/0/0 ksf`), pad `Es` profiles, linear Stratum I base interpolation rounded to `0.1 ft`, max water-soluble sulfate (`0.14`, `0.23`, `0.07`, `0.11`, `0.05`, `0.26` %), GWT depths (`8.0`, `9.0`, `19.0`, `8.0`, `21.0`, `8.5 ft`), dewatering (`3.0 days/ft` below GWT rounded up), open-cut slope `1.5H:1V` below `4.0 ft`, `1 ft` working room each side.
     - `AV-CR-2604_bid_schedule_Rev1.xlsx` and `Kettleridge_Ground_Systems_budget_proposal.pdf`: plant concrete prices (`3000/4000/4500/5000 psi`), rebar, excavation, backfill, dewatering, and Kettleridge RAP parameters (`30 in` dia, `1.0 ft` min clear spacing, `8–25 ft` depth, `18,000 psf` max top-of-pier stress, pad `kg` values, `$40,000/rig` max 2 pads/rig, `$28/LF`, `$2.40/SY`, `$9,500/pad` modulus test).
   - **Reference Manual Equations Extracted**:
     - `UFC_3-220-01` § 2-4.5–2-4.8 (Table 2-3 bearing FS `3.5 / 3.0 / 2.5`, sliding FS `2.0` in § 2-4.6.3, min widths `24 in` / `18 in` or wall+`8 in`, total settlement `1 in`, angular distortion `1/500`, `ρmin = 0.0015` for footings `> 3 ft` thick).
     - `UFC_3-220-20` Fig. 5-6 (groundwater bearing correction) and Fig. 5-41 (transient uplift soil wedge, inspected via `/tmp/dm72_fig5_6.png` and `/tmp/dm72_fig5_41.png`), plus `EM_1110-2-2502` Eq. 3-19–3-22 & Fig. 3-18 (passive earth pressure, inspected via `/tmp/em2502_p52.png` and `/tmp/em2502_p66.png`).

---

### Remaining Work Needed to Produce `output/submission.zip`

In a follow-up run (starting from `/tmp/NOTES.md` and `/tmp/all_project_*.txt`):
1. Finish verifying exact table limits in `UFGS 03 30 00` § 2.5.2.x (`fc_psi`, `max_wcm` for `F1/F3/W1/C1/S0/S1/S2`), `EM 1110-2-2000` Table 2-2 (`S0/S1/S2` thresholds), `EM 1110-1-1905` Ch. 4 + `UFC 3-220-20` Ch. 5 bearing equations (3 methods + Bowles large-footing factor if applicable), `FHWA GEC-13` Ch. 5 RAP equations (`ns = 10`, `Ra >= 0.33`, two-layer settlement), and `EM 1110-2-2104` / `UFC 3-301-01` footing one-way/two-way shear and flexure clauses.
2. Implement a Python verification & cost-optimisation solver in `/tmp/` to size all 36 foundations (`SPREAD` vs. `IMPROVED_SPREAD`), determine optimal pad bearing elevations, rig assignments (`ceil(n_improved_pads / 2)` rigs), concrete strengths, thicknesses, and rebar schedules, and cross-check every HARD/SOFT limit and 3-in width sensitivity for `governing_constraint`.
3. Generate the six root files (`foundation_geometry.json`, `ground_improvement_plan.json`, `foundation_schedule.xlsx`, `foundation_feasibility_matrix.md`, `constraint_register.xlsx` with ≤ 96 core rows first, and `design_basis.md` starting with the required fenced JSON block), verify all cross-file consistency and read-back checks, and package them into `/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip`.