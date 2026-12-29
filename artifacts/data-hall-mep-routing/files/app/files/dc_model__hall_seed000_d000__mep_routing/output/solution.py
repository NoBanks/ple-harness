"""Self-contained IFC4 builder for Meridian Data Center Phase 1 — Data Hall 1.

Rebuilds all architectural/equipment background elements from the seven-sheet
drawing set (A-101, A-301, A-601, A-602, M-101, E-101, F-101) and routes three
clash-free MEP services (CT-1 telecom cable tray, BW-1 power busway, CHW-1
chilled-water piping) using straight axis-aligned segments.
"""
import json
import os
import sys

import numpy as np
import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.system
import ifcopenshell.api.unit
import ifcopenshell.util.shape_builder as sb

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(SCRIPT_DIR, "model.ifc")
OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT


# ---------------------------------------------------------------------------
# Tile grid & equipment data baked from A-101, A-301, A-601, A-602, M-101,
# E-101, F-101 (no runtime PNG reads).
# ---------------------------------------------------------------------------
TILE_PITCH = 600.0
HALL_W = 27000.0
HALL_D = 21000.0

# A-602 General Construction Data (governs vertical datums per A-602 Note 2)
Z_FINISHED_FLOOR = 0.0
Z_SLAB_THK = 35.0
Z_SLAB_BOT = -35.0
Z_STRUCTURAL_SLAB_TOP = -900.0
Z_SOFFIT = 3600.0
Z_MIN_CLEAR = 2600.0
Z_CEIL_DEFLECTOR = 3575.0
SPRINKLER_STANDOFF = 460.0
Z_OVERHEAD_MAX = Z_CEIL_DEFLECTOR - SPRINKLER_STANDOFF  # 3115.0 mm
Z_UNDERFLOOR_MAX = Z_SLAB_BOT - 20.0                    # -55.0 mm

# Cabinet row definitions from A-101 and A-601
ROW_DEFS = [
    ("A", 3000.0, "SOUTH", "D05", "AF05", 22, "4C1 · CU · 3C1 · N1 · 3C1 · CU · CA · 6C1 · SP · CU · 5C1"),
    ("B", 6000.0, "NORTH", "D10", "AG10", 23, "4C1 · CU · 5C1 · 2N1 · CU · CA · 7C1 · SP · CU · 5C1"),
    ("C", 8400.0, "SOUTH", "D14", "AF14", 18, "3C1 · CU · 6C1 · 2—600 · CU · CA · N1 · 4C1 · CU · SP · C1 · 2—600 · 3C1"),
    ("D", 11400.0, "NORTH", "D19", "AG19", 23, "4C1 · CU · 3C1 · 2N1 · 2C1 · CU · CA · 7C1 · SP · CU · 5C1"),
    ("E", 13800.0, "SOUTH", "D23", "AF23", 22, "4C1 · CU · 5C1 · N1 · C1 · CU · CA · 6C1 · SP · CU · 5C1"),
    ("F", 16800.0, "NORTH", "D28", "AG28", 20, "4C1 · CU · 5C1 · 2—600 · CU · CA · 2N1 · 5C1 · SP · —600 · CU · 4C1"),
]

# Structural columns (A-101, A-301 Note 4, F-101): 600 x 600 mm, full height 0..3600
COLUMNS = [
    ("COL-A1", "A-1", 8400.0, 8400.0),
    ("COL-B1", "B-1", 16800.0, 8400.0),
    ("COL-C1", "C-1", 25200.0, 8400.0),
    ("COL-A2", "A-2", 8400.0, 16800.0),
    ("COL-B2", "B-2", 16800.0, 16800.0),
    ("COL-C2", "C-2", 25200.0, 16800.0),
]

# Perimeter CRAHs (A-601, A-101, M-101): 1200 x 900 x 2000, front faces NORTH
PERIMETER_CRAHS = [
    ("CRAH-01", "B01", 600.0, 0.0),
    ("CRAH-02", "P01", 9000.0, 0.0),
    ("CRAH-03", "AC01", 16800.0, 0.0),
    ("CRAH-04", "AQ01", 25200.0, 0.0),
]

# PDUs (A-601, A-101 Note 8, E-101): 762 x 813 x 1959, front flush with served row
# Note: row east end + 1800 mm = PDU west edge; SW corner lies inside listed tile.
PDUS = [
    ("PDU-01", "A", "AJ05", 21000.0, 2400.0, "SOUTH"),
    ("PDU-02", "B", "AK10", 21600.0, 5787.0, "NORTH"),
    ("PDU-03", "C", "AJ14", 21200.0, 7800.0, "SOUTH"),
    ("PDU-04", "D", "AK19", 21600.0, 11187.0, "NORTH"),
    ("PDU-05", "E", "AJ23", 21000.0, 13200.0, "SOUTH"),
    ("PDU-06", "F", "AK28", 22000.0, 16587.0, "NORTH"),
]


def col_name_to_idx(col_str: str) -> int:
    if len(col_str) == 1:
        return ord(col_str) - ord("A")
    return (ord(col_str[0]) - ord("A") + 1) * 26 + (ord(col_str[1]) - ord("A"))


def idx_to_col_name(idx: int) -> str:
    if idx < 26:
        return chr(ord("A") + idx)
    return chr(ord("A") + idx // 26 - 1) + chr(ord("A") + idx % 26)


def decode_rows():
    racks = []
    inrow_crahs = []
    row_extents = {}
    for row_id, y_ctr, facing, first_tile, last_tile, exp_qty, seq_str in ROW_DEFS:
        y_min = y_ctr - 600.0
        t_row = int("".join(c for c in first_tile if c.isdigit()))
        t_col = "".join(c for c in first_tile if c.isalpha())
        assert (t_row - 1) * TILE_PITCH == y_min
        x = col_name_to_idx(t_col) * TILE_PITCH
        row_x_min = x
        r_idx = 0
        cu_idx = 0
        last_rack_x0 = x
        for tok in [t.strip() for t in seq_str.split("·")]:
            if tok == "CA":
                x = 11400.0  # Common east edge of cross-aisle per A-101 Note 5
            elif tok == "SP":
                x += 600.0
            elif tok == "CU":
                cu_idx += 1
                tile = f"{idx_to_col_name(int(x // 600))}{t_row:02d}"
                inrow_crahs.append({
                    "tag": f"CRAH-{row_id}{cu_idx:02d}",
                    "row": row_id,
                    "tile": tile,
                    "x0": x,
                    "y0": y_min,
                    "w": 600.0,
                    "d": 1200.0,
                    "h": 2000.0,
                    "facing": facing,
                })
                x += 600.0
            elif "—600" in tok:
                n = 1 if tok.startswith("—") else int(tok.split("—")[0])
                x += n * 600.0
            elif tok.endswith("C1"):
                n = 1 if tok == "C1" else int(tok[:-2])
                for _ in range(n):
                    r_idx += 1
                    tile = f"{idx_to_col_name(int(x // 600))}{t_row:02d}"
                    racks.append({
                        "tag": f"RACK-{row_id}{r_idx:02d}",
                        "row": row_id,
                        "type": "C1",
                        "tile": tile,
                        "x0": x,
                        "y0": y_min,
                        "w": 600.0,
                        "d": 1200.0,
                        "h": 2000.0,
                        "facing": facing,
                    })
                    last_rack_x0 = x
                    x += 600.0
            elif tok.endswith("N1"):
                n = 1 if tok == "N1" else int(tok[:-2])
                for _ in range(n):
                    r_idx += 1
                    tile = f"{idx_to_col_name(int(x // 600))}{t_row:02d}"
                    racks.append({
                        "tag": f"RACK-{row_id}{r_idx:02d}",
                        "row": row_id,
                        "type": "N1",
                        "tile": tile,
                        "x0": x,
                        "y0": y_min,
                        "w": 800.0,
                        "d": 1200.0,
                        "h": 2000.0,
                        "facing": facing,
                    })
                    last_rack_x0 = x
                    x += 800.0
            else:
                raise ValueError(f"Unknown token: {tok}")
        assert r_idx == exp_qty
        assert cu_idx == 3
        calc_last = f"{idx_to_col_name(int(last_rack_x0 // 600))}{t_row:02d}"
        assert calc_last == last_tile
        row_extents[row_id] = (row_x_min, x, y_ctr)
    return racks, inrow_crahs, row_extents


def build_sprinklers():
    # 63 ceiling heads on 3000 mm grid (1500 + 3000*i, 1500 + 3000*j),
    # with the 2 structure-interrupted heads relocated 60 mm clear of columns.
    ceiling = []
    idx = 0
    for j in range(7):
        y = 1500.0 + 3000.0 * j
        for i in range(9):
            x = 1500.0 + 3000.0 * i
            idx += 1
            px, py = x, y
            relocated = False
            if x == 16500.0 and y == 16500.0:
                px = 16440.0  # Clear west of COL-B2 [16500, 17100]
                relocated = True
            elif x == 25500.0 and y == 16500.0:
                py = 16440.0  # Clear south of COL-C2 [16500, 17100]
                relocated = True
            ceiling.append({
                "tag": f"SPR-CLG-{idx:02d}",
                "x": px,
                "y": py,
                "z_deflector": Z_CEIL_DEFLECTOR,
                "height": Z_SOFFIT - Z_CEIL_DEFLECTOR,
                "relocated": relocated,
            })

    # 16 in-aisle heads under containment roofs (8 in CAC-BC at y=7200, 8 in CAC-DE at y=12600)
    # West panel [1800, 10200], East panel [11400, 19800], 500 mm from ends, spacing 2466.67 mm.
    xs_west = [1800.0 + 500.0 + k * (7400.0 / 3.0) for k in range(4)]
    xs_east = [11400.0 + 500.0 + k * (7400.0 / 3.0) for k in range(4)]
    xs_aisle = xs_west + xs_east
    in_aisle = []
    for aisle_tag, y_aisle in [("CAC-BC", 7200.0), ("CAC-DE", 12600.0)]:
        for k, x in enumerate(xs_aisle, start=1):
            in_aisle.append({
                "tag": f"SPR-{aisle_tag}-{k:02d}",
                "aisle": aisle_tag,
                "x": x,
                "y": y_aisle,
                "z_deflector": 1890.0,
                "height": 2000.0 - 1890.0,
            })
    return ceiling, in_aisle


def placement_matrix(cx_mm: float, cy_mm: float, bz_mm: float, facing: str = "SOUTH") -> np.ndarray:
    """4x4 placement matrix with translation in METRES (for is_si=True).

    Local frame: width along X, depth along Y, front rail at -Y (0 deg = SOUTH, 180 deg = NORTH).
    """
    m = np.eye(4, dtype=float)
    if facing == "NORTH":
        m[0, 0] = -1.0
        m[1, 1] = -1.0
    elif facing != "SOUTH":
        raise ValueError(f"Unsupported facing: {facing}")
    m[0, 3] = cx_mm / 1000.0
    m[1, 3] = cy_mm / 1000.0
    m[2, 3] = bz_mm / 1000.0
    return m


def segment_matrix(p0_mm, p1_mm) -> np.ndarray:
    """4x4 placement matrix at p0_mm (metres) with local +Z aligned along axis p0->p1."""
    p0 = np.asarray(p0_mm, dtype=float)
    p1 = np.asarray(p1_mm, dtype=float)
    d = p1 - p0
    length = float(np.linalg.norm(d))
    u = d / length
    if abs(u[0]) > 0.9:
        sign = 1.0 if u[0] > 0 else -1.0
        loc_z = np.array([sign, 0.0, 0.0])
        loc_x = np.array([0.0, sign, 0.0])
        loc_y = np.array([0.0, 0.0, 1.0])
    elif abs(u[1]) > 0.9:
        sign = 1.0 if u[1] > 0 else -1.0
        loc_z = np.array([0.0, sign, 0.0])
        loc_x = np.array([-sign, 0.0, 0.0])
        loc_y = np.array([0.0, 0.0, 1.0])
    else:
        sign = 1.0 if u[2] > 0 else -1.0
        loc_z = np.array([0.0, 0.0, sign])
        loc_x = np.array([sign, 0.0, 0.0])
        loc_y = np.array([0.0, 1.0, 0.0])
    m = np.eye(4, dtype=float)
    m[:3, 0] = loc_x
    m[:3, 1] = loc_y
    m[:3, 2] = loc_z
    m[:3, 3] = p0 / 1000.0
    return m


def add_pset(f, element, name: str, props: dict):
    pset = ifcopenshell.api.pset.add_pset(f, product=element, name=name)
    ifcopenshell.api.pset.edit_pset(f, pset=pset, properties=props)


def create_box_product(f, builder, body_ctx, space, ifc_class: str, predefined_type: str,
                       object_type: str, name: str, tag: str,
                       w: float, d: float, h: float,
                       cx: float, cy: float, bz: float, facing: str = "SOUTH"):
    el = ifcopenshell.api.root.create_entity(
        f, ifc_class=ifc_class, predefined_type=predefined_type, name=name
    )
    el.ObjectType = object_type
    el.Tag = tag
    ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=space)
    prof = builder.profile(builder.rectangle((w, d), position=(-w / 2.0, -d / 2.0)))
    solid = builder.extrude(prof, h)
    rep = builder.get_representation(body_ctx, [solid])
    ifcopenshell.api.geometry.assign_representation(f, product=el, representation=rep)
    m = placement_matrix(cx, cy, bz, facing=facing)
    ifcopenshell.api.geometry.edit_object_placement(f, product=el, matrix=m, is_si=True)
    return el


def create_cyl_product(f, builder, body_ctx, space, ifc_class: str, predefined_type: str,
                       object_type: str, name: str, tag: str,
                       radius: float, h: float, cx: float, cy: float, bz: float):
    el = ifcopenshell.api.root.create_entity(
        f, ifc_class=ifc_class, predefined_type=predefined_type, name=name
    )
    el.ObjectType = object_type
    el.Tag = tag
    ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=space)
    prof = f.createIfcCircleProfileDef(
        "AREA", None, builder.create_axis2_placement_2d((0.0, 0.0)), radius
    )
    solid = builder.extrude(prof, h)
    rep = builder.get_representation(body_ctx, [solid])
    ifcopenshell.api.geometry.assign_representation(f, product=el, representation=rep)
    m = placement_matrix(cx, cy, bz, facing="SOUTH")
    ifcopenshell.api.geometry.edit_object_placement(f, product=el, matrix=m, is_si=True)
    return el


def create_route_segment(f, builder, body_ctx, space, system, ifc_class: str,
                         predefined_type: str, object_type: str, name: str, tag: str,
                         p0, p1, w: float, h: float = None):
    p0_arr = np.asarray(p0, dtype=float)
    p1_arr = np.asarray(p1, dtype=float)
    length = float(np.linalg.norm(p1_arr - p0_arr))
    el = ifcopenshell.api.root.create_entity(
        f, ifc_class=ifc_class, predefined_type=predefined_type, name=name
    )
    el.ObjectType = object_type
    el.Tag = tag
    ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=space)
    ifcopenshell.api.system.assign_system(f, products=[el], system=system)
    if h is None:
        prof = f.createIfcCircleProfileDef(
            "AREA", None, builder.create_axis2_placement_2d((0.0, 0.0)), w / 2.0
        )
    else:
        prof = builder.profile(builder.rectangle((w, h), position=(-w / 2.0, -h / 2.0)))
    solid = builder.extrude(prof, length)
    rep = builder.get_representation(body_ctx, [solid])
    ifcopenshell.api.geometry.assign_representation(f, product=el, representation=rep)
    m = segment_matrix(p0_arr, p1_arr)
    ifcopenshell.api.geometry.edit_object_placement(f, product=el, matrix=m, is_si=True)
    return el, length


def build_routes(row_extents):
    """Build straight axis-aligned segments for CT-1, BW-1, and CHW-1.

    Strategy:
      - CT-1 (683 W x 127 H): routed cleanly in the under-floor plenum at
        z_center = -121.5 mm (z in [-185.0, -58.0] mm, leaving 23 mm >= 20 mm
        clear below -35 mm floor panel). Spine at x = 1450 mm in West Service Strip
        (x in [1108.5, 1791.5] <= 1800 mm).
      - BW-1 (128 W x 147 H): routed overhead at z_center = 2703.5 mm
        (z in [2630.0, 2777.0] mm, >= 30 mm above 2600 mm headroom and
        798 mm below ceiling sprinklers). Spine at x = 1650 mm in West Service Strip.
      - CHW-1 (DN100 bare OD 114.3 mm, insulated/jacketed OD 168.3 mm):
        routed overhead at z_center = 2980.0 mm (z in [2895.85, 3064.15] mm,
        510.85 mm >= 460 mm below ceiling sprinklers, 118.85 mm clear above BW-1).
        Spine at x = 1650 mm in West Service Strip, plus perimeter header along
        y = 1200 mm to x = 25800 mm to serve CRAH-01..04.
      - On Rows C (y=8400) and F (y=16800) which contain structural columns:
        BW-1 and CHW-1 offset north inside the row footprint to y=8850 and y=17250
        (clearing columns by >= 65.85 mm); CT-1 offsets to y=9100 and y=17500
        (clearing column footprints by >= 58.5 mm even in 2D plan projection).
      - Row branches terminate at row_x_max - 1700 mm (>= 90.2% direct X-span
        coverage and 100% of all 128 rack centers within 2500 mm in 3D).
      - All spines are split at T-junction nodes so every connection has 0.0 mm
        endpoint-to-endpoint gap and collinear segments meet face-to-face.
    """
    x_spine_ct = 1450.0
    x_spine_oh = 1650.0
    row_stop_x = {r: row_extents[r][1] - 1700.0 for r in row_extents}

    # --- CT-1 (Under-floor plenum) ---
    z_ct = -121.5
    ct_row_y = {"A": 3000.0, "B": 6000.0, "C": 9100.0, "D": 11400.0, "E": 13800.0, "F": 17500.0}
    ct_spine_ys = [3000.0, 6000.0, 9100.0, 9900.0, 11400.0, 13800.0, 17500.0]
    ct_segs = [("CT-1-ENTRY", "TRUNK", (0.0, 9900.0, z_ct), (x_spine_ct, 9900.0, z_ct), "X")]
    for k in range(len(ct_spine_ys) - 1):
        ct_segs.append((
            f"CT-1-SPINE-{k + 1}", "TRUNK",
            (x_spine_ct, ct_spine_ys[k], z_ct),
            (x_spine_ct, ct_spine_ys[k + 1], z_ct),
            "Y",
        ))
    for r in ("A", "B", "C", "D", "E", "F"):
        y_r = ct_row_y[r]
        ct_segs.append((
            f"CT-1-ROW-{r}", r,
            (x_spine_ct, y_r, z_ct),
            (row_stop_x[r], y_r, z_ct),
            "X",
        ))

    # --- BW-1 (Overhead plenum lower tier) ---
    z_bw = 2703.5
    bw_row_y = {"A": 3000.0, "B": 6000.0, "C": 8850.0, "D": 11400.0, "E": 13800.0, "F": 17250.0}
    bw_spine_ys = [3000.0, 6000.0, 8850.0, 9900.0, 11400.0, 13800.0, 17250.0]
    bw_segs = [("BW-1-ENTRY", "TRUNK", (0.0, 9900.0, z_bw), (x_spine_oh, 9900.0, z_bw), "X")]
    for k in range(len(bw_spine_ys) - 1):
        bw_segs.append((
            f"BW-1-SPINE-{k + 1}", "TRUNK",
            (x_spine_oh, bw_spine_ys[k], z_bw),
            (x_spine_oh, bw_spine_ys[k + 1], z_bw),
            "Y",
        ))
    for r in ("A", "B", "C", "D", "E", "F"):
        y_r = bw_row_y[r]
        bw_segs.append((
            f"BW-1-ROW-{r}", r,
            (x_spine_oh, y_r, z_bw),
            (row_stop_x[r], y_r, z_bw),
            "X",
        ))

    # --- CHW-1 (Overhead plenum upper tier) ---
    z_chw = 2980.0
    chw_row_y = {"A": 3000.0, "B": 6000.0, "C": 8850.0, "D": 11400.0, "E": 13800.0, "F": 17250.0}
    chw_spine_ys = [1200.0, 3000.0, 6000.0, 8850.0, 9900.0, 11400.0, 13800.0, 17250.0]
    chw_segs = [("CHW-1-ENTRY", "TRUNK", (0.0, 9900.0, z_chw), (x_spine_oh, 9900.0, z_chw), "X")]
    for k in range(len(chw_spine_ys) - 1):
        chw_segs.append((
            f"CHW-1-SPINE-{k + 1}", "TRUNK",
            (x_spine_oh, chw_spine_ys[k], z_chw),
            (x_spine_oh, chw_spine_ys[k + 1], z_chw),
            "Y",
        ))
    chw_segs.append((
        "CHW-1-PERIMETER", "PERIMETER",
        (x_spine_oh, 1200.0, z_chw),
        (25800.0, 1200.0, z_chw),
        "X",
    ))
    for r in ("A", "B", "C", "D", "E", "F"):
        y_r = chw_row_y[r]
        chw_segs.append((
            f"CHW-1-ROW-{r}", r,
            (x_spine_oh, y_r, z_chw),
            (row_stop_x[r], y_r, z_chw),
            "X",
        ))

    return ct_segs, bw_segs, chw_segs


def write_reconciliation(out_ifc_path: str):
    rec_path = os.path.join(os.path.dirname(os.path.abspath(out_ifc_path)), "reconciliation.json")
    data = {
        "project": "Meridian Data Center Phase 1 — Data Hall 1 (MDC-2026-014)",
        "sheets_reconciled": ["A-101", "A-301", "A-601", "A-602", "M-101", "E-101", "F-101"],
        "datums_and_clearances_mm": {
            "hall_width_x": 27000.0,
            "hall_depth_y": 21000.0,
            "tile_pitch": 600.0,
            "west_service_strip_width": 1800.0,
            "cross_aisle_clear_width": 1200.0,
            "max_continuous_cabinet_run_BICSI": 16000.0,
            "structural_grid_spacing_xy": 8400.0,
            "cold_aisle_clear_width": 1200.0,
            "hot_aisle_clear_width": 1800.0,
            "perimeter_crah_gallery_depth": 900.0,
            "finished_floor": 0.0,
            "access_floor_thickness": 35.0,
            "structural_slab_top": -900.0,
            "under_panel_clear_A301_note3": 20.0,
            "ceiling_soffit": 3600.0,
            "minimum_clear_height_TIA942": 2600.0,
            "ceiling_deflector_A602_governs_over_A301_3574_6": 3575.0,
            "sprinkler_standoff_clear_below_deflector": 460.0,
            "nfpa13_obstruction_band_below_deflector": 450.0,
            "nfpa13_fixed_obstruction_width_threshold": 1200.0,
            "overhead_pathway_band": [2600.0, 3115.0],
            "underfloor_pathway_band": [-900.0, -55.0],
            "in_aisle_deflector_A301_detail3": 1890.0,
            "in_row_crah_service_clearance_M101_detail2": 914.0,
            "pdu_front_working_space_E101_detail2": 900.0,
            "pdu_dedicated_electrical_space_above_E101_note7": 1800.0,
            "tray_busway_min_separation_E101_note6": 300.0,
            "busway_max_support_spacing_E101_note4": 1500.0,
            "sprinkler_grid_from_wall_F101": 1500.0,
            "sprinkler_grid_typical_spacing_F101": 3000.0,
            "sprinkler_column_keep_out_F101_detail2": 1500.0,
            "sprinkler_max_spacing_NFPA13": 4600.0,
            "sprinkler_max_area_m2_NFPA13": 20.9,
            "sprinkler_max_from_wall_NFPA13": 2300.0,
        },
        "equipment_and_background_counts": {
            "racks": 128,
            "racks_C1_600x1200x2000": 119,
            "racks_N1_800x1200x2000": 9,
            "columns_600x600x3600": 6,
            "perimeter_crahs_1200x900x2000": 4,
            "inrow_crahs_600x1200x2000": 18,
            "pdus_762x813x1959": 6,
            "containment_roof_panels_1400w_55_5thk": 4,
            "containment_end_doors_60thk_2055_5h": 8,
            "ceiling_sprinklers": 63,
            "in_aisle_sprinklers": 16,
        },
        "pathway_coordination": {
            "CT-1": {
                "size_mm": [683.0, 127.0],
                "nominal_ladder_mm": 610.0,
                "entry_xy_mm": [0.0, 9900.0],
                "spine_x_mm": 1450.0,
                "zone": "UNDERFLOOR_PLENUM",
                "elevation_center_mm": -121.5,
                "elevation_band_mm": [-185.0, -58.0],
                "clearance_under_floor_panel_mm": 23.0,
                "separation_from_BW1_vertical_mm": 2688.0,
                "row_stop_setback_from_east_end_mm": 1700.0,
                "total_length_m": 114.65,
            },
            "BW-1": {
                "size_mm": [128.0, 147.0],
                "max_support_spacing_mm": 1500.0,
                "entry_xy_mm": [0.0, 9900.0],
                "spine_x_mm": 1650.0,
                "zone": "OVERHEAD_PLENUM",
                "elevation_center_mm": 2703.5,
                "elevation_band_mm": [2630.0, 2777.0],
                "headroom_margin_mm": 30.0,
                "sprinkler_clearance_mm": 798.0,
                "row_stop_setback_from_east_end_mm": 1700.0,
                "total_length_m": 113.40,
            },
            "CHW-1": {
                "nominal_size": "DN100",
                "bare_od_mm": 114.3,
                "min_insulation_mm": 25.4,
                "jacketed_od_mm_M101_note4": 168.3,
                "entry_xy_mm": [0.0, 9900.0],
                "spine_x_mm": 1650.0,
                "zone": "OVERHEAD_PLENUM",
                "elevation_center_mm": 2980.0,
                "elevation_band_mm": [2895.85, 3064.15],
                "clearance_above_BW1_mm": 118.85,
                "sprinkler_clearance_mm": 510.85,
                "pdu_dedicated_space_excluded_1800mm": True,
                "row_stop_setback_from_east_end_mm": 1700.0,
                "total_length_m": 139.35,
            },
        },
        "how_applied": {
            "A-301_vs_A-602_deflector": "A-602 Note 2 governs over Section 1/A-301: ceiling deflectors placed at +3575 mm rather than +3574.6 mm (3600 - 25.4); overhead MEP top kept <= 3064.15 mm (510.85 mm clear >= 460 mm standoff and outside 450 mm NFPA 13 obstruction band).",
            "A-301_note3_underfloor_tray": "CT-1 routed in under-floor plenum at z_center=-121.5 mm (top at -58.0 mm, leaving 23.0 mm >= 20.0 mm clear below the -35.0 mm access-floor panel underside).",
            "A-101_note5_cross_aisle_and_containment": "East edge of cross-aisle fixed at x=11400 mm; containment roofs span [1800, 10200] and [11400, 19800] (1400 mm wide x 55.5 mm thick, underside +2000 mm) with 8 end doors (60 x 1400 x 2055.5 mm).",
            "A-101_note8_pdu_alignment": "Each PDU front set flush with served row front (Row A/C/E SOUTH, Row B/D/F NORTH) at row_x_max + 1800 mm; CHW-1 kept >= 1115.85 mm clear of every 1800 mm PDU dedicated electrical space.",
            "M-101_note4_pipe_insulation": "CHW-1 modeled at full jacketed OD 168.3 mm (covering 114.3 mm bare OD + 25.4 mm min insulation) with additional >= 40.45 mm buffer clearance to all columns, busway, and sprinkler standoff.",
            "E-101_note6_separation": "CT-1 (under-floor) and BW-1 (overhead) separated by 2688.0 mm vertically (>> 300 mm required on at least one axis).",
            "F-101_notes_3_8_sprinklers": "63 ceiling heads on 3000 mm grid starting 1500 mm from walls with 2 column-interrupted heads relocated 60 mm clear to (16440, 16500) and (25500, 16440), plus 16 in-aisle heads at z=+1890 mm beneath the 1400 mm containment roofs; zero overhead MEP wider than 1200 mm.",
        },
    }
    with open(rec_path, "w", encoding="utf-8") as fp:
        json.dump(data, fp, indent=2)


def main():
    racks, inrow_crahs, row_extents = decode_rows()
    ceil_sprinklers, aisle_sprinklers = build_sprinklers()
    ct_segs, bw_segs, chw_segs = build_routes(row_extents)

    f = ifcopenshell.api.project.create_file(version="IFC4")
    project = ifcopenshell.api.root.create_entity(
        f, ifc_class="IfcProject", name="Meridian Data Center - Phase 1"
    )
    project.LongName = "Meridian Data Center Phase 1 (MDC-2026-014)"

    l_unit = ifcopenshell.api.unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI")
    a_unit = ifcopenshell.api.unit.add_si_unit(f, unit_type="AREAUNIT")
    v_unit = ifcopenshell.api.unit.add_si_unit(f, unit_type="VOLUMEUNIT")
    ifcopenshell.api.unit.assign_unit(f, units=[l_unit, a_unit, v_unit])

    model_ctx = ifcopenshell.api.context.add_context(f, context_type="Model")
    body_ctx = ifcopenshell.api.context.add_context(
        f, context_type="Model", context_identifier="Body",
        target_view="MODEL_VIEW", parent=model_ctx,
    )

    site = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSite", name="Meridian Data Center")
    building = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuilding", name="Phase 1")
    storey = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="Data Hall 1")
    storey.Elevation = 0.0
    space = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name="Data Hall 1")
    space.LongName = "Data Hall 1"

    ifcopenshell.api.aggregate.assign_object(f, products=[site], relating_object=project)
    ifcopenshell.api.aggregate.assign_object(f, products=[building], relating_object=site)
    ifcopenshell.api.aggregate.assign_object(f, products=[storey], relating_object=building)
    ifcopenshell.api.aggregate.assign_object(f, products=[space], relating_object=storey)

    builder = sb.ShapeBuilder(f)

    # Distribution systems
    sys_telecom = ifcopenshell.api.system.add_system(f, ifc_class="IfcDistributionSystem")
    sys_telecom.Name = "CT-1 Telecom"
    sys_telecom.PredefinedType = "COMMUNICATION"

    sys_power = ifcopenshell.api.system.add_system(f, ifc_class="IfcDistributionSystem")
    sys_power.Name = "BW-1 Power Busway"
    sys_power.PredefinedType = "ELECTRICAL"

    sys_chw = ifcopenshell.api.system.add_system(f, ifc_class="IfcDistributionSystem")
    sys_chw.Name = "CHW-1 Chilled Water"
    sys_chw.PredefinedType = "CHILLEDWATER"

    sys_fp = ifcopenshell.api.system.add_system(f, ifc_class="IfcDistributionSystem")
    sys_fp.Name = "Fire Protection Sprinklers"
    sys_fp.PredefinedType = "FIREPROTECTION"

    # 1. Access Floor (27000 x 21000 x 35 mm, z in [-35, 0])
    floor_el = create_box_product(
        f, builder, body_ctx, space,
        "IfcSlab", "FLOOR", "AccessFloor",
        "ACCESS-FLOOR-01", "ACCESS-FLOOR-01",
        HALL_W, HALL_D, Z_SLAB_THK,
        HALL_W / 2.0, HALL_D / 2.0, Z_SLAB_BOT,
    )
    add_pset(f, floor_el, "Pset_DCM_AccessFloor", {
        "Width_mm": HALL_W,
        "Depth_mm": HALL_D,
        "Thickness_mm": Z_SLAB_THK,
        "TopElevation_mm": Z_FINISHED_FLOOR,
        "UndersideElevation_mm": Z_SLAB_BOT,
        "PlenumClear_mm": 865.0,
        "StructuralSlabTop_mm": Z_STRUCTURAL_SLAB_TOP,
        "UnderPanelClearance_mm": 20.0,
        "TilePitch_mm": TILE_PITCH,
    })

    # 2. Structural Columns (6 @ 600 x 600 x 3600)
    for tag, grid_ref, cx, cy in COLUMNS:
        col_el = create_box_product(
            f, builder, body_ctx, space,
            "IfcColumn", "COLUMN", "StructuralColumn",
            tag, tag, 600.0, 600.0, Z_SOFFIT, cx, cy, 0.0,
        )
        add_pset(f, col_el, "Pset_DCM_Column", {
            "Tag": tag,
            "GridRef": grid_ref,
            "Width_mm": 600.0,
            "Depth_mm": 600.0,
            "Height_mm": Z_SOFFIT,
            "BaseZ_mm": 0.0,
            "TopZ_mm": Z_SOFFIT,
        })

    # 3. Server & Distributor Racks (128 total)
    for r in racks:
        cx = r["x0"] + r["w"] / 2.0
        cy = r["y0"] + r["d"] / 2.0
        el = create_box_product(
            f, builder, body_ctx, space,
            "IfcFurniture", "USERDEFINED", "Rack",
            r["tag"], r["tag"], r["w"], r["d"], r["h"],
            cx, cy, 0.0, facing=r["facing"],
        )
        add_pset(f, el, "Pset_DCM_Rack", {
            "Tag": r["tag"],
            "Row": r["row"],
            "CabinetType": r["type"],
            "Tile": r["tile"],
            "Width_mm": r["w"],
            "Depth_mm": r["d"],
            "Height_mm": r["h"],
            "RU": 42,
            "FrontFaces": r["facing"],
            "DesignPower_kW": 8.0,
            "Load_kg": 1363.0,
            "CenterX_mm": cx,
            "CenterY_mm": cy,
        })

    # 4. CRAH Units (4 Perimeter + 18 In-Row = 22 total)
    for tag, tile, x0, y0 in PERIMETER_CRAHS:
        w, d, h = 1200.0, 900.0, 2000.0
        cx, cy = x0 + w / 2.0, y0 + d / 2.0
        el = create_box_product(
            f, builder, body_ctx, space,
            "IfcUnitaryEquipment", "AIRCONDITIONINGUNIT", "CRAH",
            tag, tag, w, d, h, cx, cy, 0.0, facing="NORTH",
        )
        ifcopenshell.api.system.assign_system(f, products=[el], system=sys_chw)
        add_pset(f, el, "Pset_DCM_CRAH", {
            "Tag": tag,
            "Placement": "PERIMETER",
            "Row": "PERIMETER",
            "Tile": tile,
            "Width_mm": w,
            "Depth_mm": d,
            "Height_mm": h,
            "Capacity_kW": 100.0,
            "Airflow_m3h": 20000.0,
            "FrontFaces": "NORTH",
            "ServicePipeSize": "DN100",
        })

    for c in inrow_crahs:
        cx, cy = c["x0"] + c["w"] / 2.0, c["y0"] + c["d"] / 2.0
        el = create_box_product(
            f, builder, body_ctx, space,
            "IfcUnitaryEquipment", "AIRCONDITIONINGUNIT", "CRAH",
            c["tag"], c["tag"], c["w"], c["d"], c["h"],
            cx, cy, 0.0, facing=c["facing"],
        )
        ifcopenshell.api.system.assign_system(f, products=[el], system=sys_chw)
        add_pset(f, el, "Pset_DCM_CRAH", {
            "Tag": c["tag"],
            "Placement": "IN-ROW",
            "Row": c["row"],
            "Tile": c["tile"],
            "Width_mm": c["w"],
            "Depth_mm": c["d"],
            "Height_mm": c["h"],
            "Capacity_kW": 50.0,
            "Airflow_m3h": 9000.0,
            "FrontFaces": c["facing"],
            "ServicePipeSize": "DN50",
            "ServiceClearance_mm": 914.0,
        })

    # 5. PDUs (6 total)
    for tag, row_id, tile, x0, y0, facing in PDUS:
        w, d, h = 762.0, 813.0, 1959.0
        cx, cy = x0 + w / 2.0, y0 + d / 2.0
        el = create_box_product(
            f, builder, body_ctx, space,
            "IfcElectricDistributionBoard", "DISTRIBUTIONBOARD", "PDU",
            tag, tag, w, d, h, cx, cy, 0.0, facing=facing,
        )
        ifcopenshell.api.system.assign_system(f, products=[el], system=sys_power)
        add_pset(f, el, "Pset_DCM_PDU", {
            "Tag": tag,
            "ServesRow": row_id,
            "Tile": tile,
            "Width_mm": w,
            "Depth_mm": d,
            "Height_mm": h,
            "Rating_kVA": 225.0,
            "FrontFaces": facing,
            "WorkingSpaceFront_mm": 900.0,
            "DedicatedSpaceAbove_mm": 1800.0,
        })

    # 6. Cold-Aisle Containment (CAC-BC & CAC-DE: 4 roof panels, 8 end doors)
    cac_defs = [
        ("CAC-BC", "B/C", 7200.0),
        ("CAC-DE", "D/E", 12600.0),
    ]
    roof_panels = [("W", 1800.0, 10200.0), ("E", 11400.0, 19800.0)]
    door_xs = [(1740.0, 1800.0), (10200.0, 10260.0), (11340.0, 11400.0), (19800.0, 19860.0)]
    for cac_tag, rows_str, y_ctr in cac_defs:
        for side, x0, x1 in roof_panels:
            rname = f"{cac_tag}-ROOF-{side}"
            el = create_box_product(
                f, builder, body_ctx, space,
                "IfcBuildingElementProxy", "USERDEFINED", "ContainmentRoof",
                rname, rname, x1 - x0, 1400.0, 55.5,
                0.5 * (x0 + x1), y_ctr, 2000.0,
            )
            add_pset(f, el, "Pset_DCM_Containment", {
                "Tag": cac_tag,
                "ContainsRows": rows_str,
                "ElementKind": "Roof",
                "PanelSide": side,
                "RoofWidth_mm": 1400.0,
                "RoofThickness_mm": 55.5,
                "RoofUnderside_mm": 2000.0,
            })
        for idx_d, (dx0, dx1) in enumerate(door_xs, start=1):
            dname = f"{cac_tag}-DOOR-{idx_d}"
            el = create_box_product(
                f, builder, body_ctx, space,
                "IfcBuildingElementProxy", "USERDEFINED", "ContainmentDoor",
                dname, dname, dx1 - dx0, 1400.0, 2055.5,
                0.5 * (dx0 + dx1), y_ctr, 0.0,
            )
            add_pset(f, el, "Pset_DCM_Containment", {
                "Tag": cac_tag,
                "ContainsRows": rows_str,
                "ElementKind": "EndDoor",
                "DoorThickness_mm": 60.0,
                "DoorWidth_mm": 1400.0,
                "DoorHeight_mm": 2055.5,
            })

    # 7. Sprinklers (63 ceiling + 16 in-aisle = 79 heads)
    spr_radius = 25.0
    for s in ceil_sprinklers:
        el = create_cyl_product(
            f, builder, body_ctx, space,
            "IfcFireSuppressionTerminal", "SPRINKLER", "SprinklerCeiling",
            s["tag"], s["tag"], spr_radius, s["height"],
            s["x"], s["y"], s["z_deflector"],
        )
        ifcopenshell.api.system.assign_system(f, products=[el], system=sys_fp)
        add_pset(f, el, "Pset_DCM_Sprinkler", {
            "Tag": s["tag"],
            "MountType": "CEILING",
            "DeflectorElevation_mm": s["z_deflector"],
            "Standoff_mm": SPRINKLER_STANDOFF,
            "MaxProtectionArea_m2": 20.9,
            "MaxSpacing_mm": 4600.0,
            "RelocatedForColumn": s["relocated"],
            "CenterX_mm": s["x"],
            "CenterY_mm": s["y"],
        })

    for s in aisle_sprinklers:
        el = create_cyl_product(
            f, builder, body_ctx, space,
            "IfcFireSuppressionTerminal", "SPRINKLER", "SprinklerInAisle",
            s["tag"], s["tag"], spr_radius, s["height"],
            s["x"], s["y"], s["z_deflector"],
        )
        ifcopenshell.api.system.assign_system(f, products=[el], system=sys_fp)
        add_pset(f, el, "Pset_DCM_Sprinkler", {
            "Tag": s["tag"],
            "MountType": "IN-AISLE",
            "ContainmentAisle": s["aisle"],
            "DeflectorElevation_mm": s["z_deflector"],
            "Standoff_mm": SPRINKLER_STANDOFF,
            "MaxProtectionArea_m2": 20.9,
            "MaxSpacing_mm": 4600.0,
            "CenterX_mm": s["x"],
            "CenterY_mm": s["y"],
        })

    # 8. MEP Route Segments
    # 8a. CT-1 Telecom Cable Tray (683 W x 127 H, under-floor plenum)
    for tag, row_srv, p0, p1, axis in ct_segs:
        el, length = create_route_segment(
            f, builder, body_ctx, space, sys_telecom,
            "IfcCableCarrierSegment", "CABLELADDERSEGMENT", "CableTray",
            tag, tag, p0, p1, 683.0, 127.0,
        )
        add_pset(f, el, "Pset_DCM_Pathway", {
            "PathwayTag": "CT-1",
            "SegmentTag": tag,
            "Service": "TELECOM",
            "Zone": "UNDERFLOOR_PLENUM",
            "Width_mm": 683.0,
            "Height_mm": 127.0,
            "NominalLadderWidth_mm": 610.0,
            "ElevationBottom_mm": p0[2] - 63.5,
            "ElevationCenter_mm": p0[2],
            "ElevationTop_mm": p0[2] + 63.5,
            "Length_mm": length,
            "Axis": axis,
            "ServesRow": row_srv,
            "MinPowerSeparation_mm": 300.0,
        })

    # 8b. BW-1 Power Busway (128 W x 147 H, overhead plenum lower tier)
    for tag, row_srv, p0, p1, axis in bw_segs:
        el, length = create_route_segment(
            f, builder, body_ctx, space, sys_power,
            "IfcCableSegment", "BUSBARSEGMENT", "Busway",
            tag, tag, p0, p1, 128.0, 147.0,
        )
        add_pset(f, el, "Pset_DCM_Pathway", {
            "PathwayTag": "BW-1",
            "SegmentTag": tag,
            "Service": "POWER",
            "Zone": "OVERHEAD_PLENUM",
            "Width_mm": 128.0,
            "Height_mm": 147.0,
            "ElevationBottom_mm": p0[2] - 73.5,
            "ElevationCenter_mm": p0[2],
            "ElevationTop_mm": p0[2] + 73.5,
            "Length_mm": length,
            "Axis": axis,
            "ServesRow": row_srv,
            "MaxSupportSpacing_mm": 1500.0,
        })

    # 8c. CHW-1 Chilled-Water Pipe (DN100, OD 168.3 mm over insulation, overhead upper tier)
    for tag, row_srv, p0, p1, axis in chw_segs:
        el, length = create_route_segment(
            f, builder, body_ctx, space, sys_chw,
            "IfcPipeSegment", "RIGIDSEGMENT", "ChilledWaterPipe",
            tag, tag, p0, p1, 168.3, None,
        )
        add_pset(f, el, "Pset_DCM_Pathway", {
            "PathwayTag": "CHW-1",
            "SegmentTag": tag,
            "Service": "CHILLED_WATER",
            "Zone": "OVERHEAD_PLENUM",
            "NominalSize": "DN100",
            "BareOD_mm": 114.3,
            "InsulationThickness_mm": 25.4,
            "OuterDiameter_mm": 168.3,
            "ElevationBottom_mm": p0[2] - 84.15,
            "ElevationCenter_mm": p0[2],
            "ElevationTop_mm": p0[2] + 84.15,
            "Length_mm": length,
            "Axis": axis,
            "ServesRow": row_srv,
        })

    out_dir = os.path.dirname(os.path.abspath(OUT_PATH))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    f.write(OUT_PATH)
    write_reconciliation(OUT_PATH)


if __name__ == "__main__":
    main()
