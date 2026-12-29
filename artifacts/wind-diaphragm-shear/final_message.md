The delegated lateral design submittal for **Building A2** at the Northern Divide Data Campus (Lewis and Clark County, Montana) has been independently audited, repaired, and packaged in `/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip`.

### Deliverables Verified in `output/submission.zip`
1. **`lateral_schedule.xlsx`** — Nine worksheets matching `templates/lateral_schedule_template.xlsx` (`DeckZones`, `ChordSchedule`, `Piers`, `ShearWalls`, `Diaphragm`, `Chords`, `Drift`, `Convergence`, `Cost`) with no blank or placeholder cells, reporting non-negative ASD (`0.6W` / `0.6D + 0.6W`) magnitudes at mesh level `L2` (`H = 5.0 ft`).
2. **`diaphragm_plan.dxf`** — Building-grid plan and dedicated `TRANSVERSE` and `LONGITUDINAL` views in feet using the seven required Spec `01 33 00` layers (`S-DIAP-SHEAR`, `S-DIAP-ZONE`, `S-WALL-REAC`, `S-CHRD`, `S-COLL`, `S-ANNO-TEXT`, `S-GRID`), explicitly stating on its face that all values are ASD (`0.6W`).
3. **`constraint_register.xlsx`** — `Register` worksheet with 88 rows citing only active governing documents (`NDDC-AHJ-014`, `TS-2026-02`, `ALTA-2025-77`, `EOR-NDDC-A2-S01`, `WT-2026-07`, `SR-2026-118`, `NDDC-A2 Federated Model 2026`, `A-101 Rev C`, `A-301 Rev C`, `PC-S02 Rev 2`, `S-201 Rev C`, `SJ-201`, `OBD-NDDC-A2 Rev 3`, `CDS-B36`, `KRS-CH`, `KRS-CN`, `UFC 3-301-01`, `29 CFR 1926.704`, `29 CFR 1926.757`, `Spec 01 33 00`, `T-204`), with no superseded or wrong-building citations and adhering to `<= 3` clauses and `<= 8` numbers per row.
4. **`calculations.pdf`** — 4-page 8-1/2 × 11 portrait calculation package covering wind pressures, parapet cantilever transfers, `DIAPH-MT 1.0` `VE-1` solver validation and `L1`/`L2`/`L3` mesh convergence, diaphragm zone checks and drift limits, chord/collector design, and shear wall reactions/connections.
5. **`design_basis.md`** — Includes both Spec `01 33 00` Section 1.6 summary tables and prose resolution of all document conflicts and as-built discrepancies (`EOR-NDDC-A2-S01` Rev 0 vs. Rev 2, `Hall B` Building A1 study, `A-101` Rev A vs. Rev C, `PC-S01` vs. 2026 IFC/`SR-2026-118` 36 ft screen wall on `N108`–`N111`, field-cut opening `S14-O1` with neglected `1.5 ft` right leg, `S10` opening location, `Z22` `4'-0"` deck span `1.15` stiffness factor, and `0.55 in` OBD deflection limit).

### Independent Verification & Repairs Made
- **Independent Re-analysis (`DIAPH-MT 1.0` & IFC Geometry):** Re-parsed all 63 panels and openings from `NDDC-A2_Federated_Model_2026.ifc`, verified the 36.00 ft screen wall in `Roof_Line_Scan_2026-08-14.ply` and `SR-2026-118`, reproduced `VE-1` benchmarks (`240` elements, `273` nodes, `10.00 kips` reactions, `185.23 plf` max shear, `2.571 kips` max chord force, `0.1669 in` max Y displacement), and cross-checked all 12 scenarios across all 9 worksheets (`ShearWalls`, `Diaphragm`, `Chords`, `Drift`, `Convergence`, `Cost`) to within `0.00005 kips` / `0.005 plf` / `0.00005 in`.
- **Repaired Inconsistencies Across Deliverables:**
  - Fixed `design_basis.md` summary compliance text where stale preliminary figures (`570.77 plf` in `Z43` and `25.69 kips` in `C-E2`) did not match the final `L2` schedule (`566.06 plf` and `25.67 kips`).
  - Fixed `calculations.pdf` (page 3) where peak X diaphragm drift (`0.3194 in`) was misattributed to `W07` instead of `W06`.
  - Fixed `diaphragm_plan.dxf` longitudinal summary annotation rounding (`0.320 in` → `0.319 in` matching `0.3194 in` in `W06`).

### Key Governing Results (ASD, `0.6W` / `0.6D + 0.6W`)
- **Wind Basis:** 2021 IBC / ASCE 7-16 Risk Category III, `V = 115 mph`, Exposure C, `Kd = 0.85`, `Kzt = 1.19`, `zg = 3,940.0 ft` (`Ke = 0.867077`), `q_h(28 ft) = 28.7458 psf`, `q_p(31 ft) = 29.3684 psf`, `q_p(36 ft) = 30.3076 psf`.
- **Roof Deck Selection (4 distinct types ≤ 4 max, `ω_d = 2.35`):**
  - `D22-36/4-2` (`S_asd = 417.02 plf`): `Z11` (`G' = 17.8`), `Z22` (`G' = 17.8 × 1.15 = 20.470 kip/in` for 4 ft joist span)
  - `D22-36/4-4` (`S_asd = 527.66 plf`, `G' = 22.9`): `Z13`, `Z21`
  - `D22-36/7-2` (`S_asd = 685.11 plf`, `G' = 25.4`): `Z33`
  - `D22-36/7-4` (`S_asd = 842.55 plf`, `G' = 32.6`): `Z12`, `Z23`, `Z31`, `Z32`, `Z41`, `Z42`, `Z43`
  - Peak unit shear = `566.06 plf` (`Z43`) ≤ `842.55 plf` ASD capacity.
- **Chords & Collectors:** `C-E2` = `PL12x1` (max `25.67 kips` ≤ `216.0 kips` comp. allow.); `C-E`, `C-W`, `K-N2` = `PL4x3/8` (max `3.64 kips` ≤ `27.0 kips`); remaining 8 lines = `PL3x3/8` (max `10.18 kips` in `K-E2` ≤ `20.3 kips`).
- **Drift & Convergence:** Max diaphragm drift = `0.3194 in` (X, `W06`) and `0.5427 in` (Y, `W01`) ≤ `0.55 in`; max pier drift = `0.0403 in` ≤ `0.84 in` (`h/400`). `L2` vs. `L3` convergence on wall line `W` in `W01` = `0.24%` (`46.2037` vs. `46.3149 kips`) ≤ `5.0%`.
- **Wall Connections & Package Cost:** All 63 panels (73 active piers; `S14-P2` `1.5 ft < 2.0 ft` neglected) pass Type `B1` (`1.40 kip/ft`, max `E201 = 13.49 kips ≤ 14.00 kips`), with `139` Type `E1` embeds and `7` Type `T1` tie-downs (`N201, N202, N204, E201, E202, E203, E204`; max `T_req = 28.47 kips ≤ 88.0 kips`). Total installed package cost = **$207,865.48** ≤ `$310,000.00` cap.