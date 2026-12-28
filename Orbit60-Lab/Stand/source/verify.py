"""ORBIT / 60 LAB Rev.C. Read back STL and STEP, check the installed assembly and bound static stability.

Use verify.py alone with pcb-interface.json. Refresh with --hull hull.json
--drills drills.json --snapshot routed.json. The hull and drills use PCB mm.
No editor, network connection or manufacturing database is used by this script.
"""
import argparse
import hashlib
import itertools as it
import json
import math
from pathlib import Path

import manifold3d as m3d
import numpy as np
import trimesh

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopAbs import TopAbs_SOLID

import twin_arc as cad

ROOT = cad.ROOT
PROFILE = Path(__file__).with_name("pcb-interface.json")
M = np.array(cad.PCB_MATRIX)
g = 9.81
A = cad.HALF_PITCH


def ensure(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_profile(hull, drills, snapshot):
    """Archive a compact conservative envelope so checks work off-line."""
    if hull and drills and snapshot:
        h = json.loads(hull.read_text(encoding="utf-8-sig"))
        dr = json.loads(drills.read_text(encoding="utf-8-sig"))
        source = json.loads(snapshot.read_text(encoding="utf-8-sig"))
        outline = source["board_outline"]
        cx = (outline["min_x_mm"]+outline["max_x_mm"])/2
        cy = (outline["min_y_mm"]+outline["max_y_mm"])/2
        pads = [p for p in source["layoutEvidence"]["freePads"] if p["pin"].startswith("TP")]
        obj = {
            "source_sha256": {"hull": digest(hull), "drills": digest(drills), "snapshot": digest(snapshot)},
            "axes": "PCB mm, origin at back center. +Y to 12 o'clock, +Z to front.",
            "pcb_bounds": [h["board"]["min"], h["board"]["max"]],
            "J5_pins": {p["pin"]: [round(p["x_mm"]-cx,4),round(p["y_mm"]-cy,4),p["net"]] for p in source["layoutEvidence"]["pads"] if p["ref"]=="J5"},
            "body_boxes": {k: [*v["min"], *v["max"]] for k, v in h.items() if k != "board"},
            "drill_fields": ["x0", "y0", "x1", "y1", "diameter"],
            "rear_probe_pads": {p["pin"]: {"net": p["net"], "layer": p["layer"],
                "x": round(p["x_mm"]-cx, 4), "y": round(p["y_mm"]-cy, 4),
                "diameter": round(max(p["shape_mil"][1:3])*.0254, 6)} for p in pads},
            "switches": {p["designator"]: p["part"] for p in source["components"]
                         if p["designator"] in ("SW1", "SW2", "SW3")},
        }
        for key in ("plain", "through"):
            obj[key] = [[round(a, 6) for a in (*d["a"], *d["b"], d["dia"])] for d in dr[key]]
        PROFILE.write_text(json.dumps(obj, separators=(",", ":"))+"\n", encoding="utf-8")
    return json.loads(PROFILE.read_text(encoding="utf-8"))


def props(obj):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(obj, p)
    return abs(p.Mass()), np.array(p.CentreOfMass().Coord())


def nearest(a, b):
    op = BRepExtrema_DistShapeShape(a, b)
    ensure(op.IsDone(), "Could not compute minimum separation")
    return op.Value()


def world(local):
    return cad.move(local, cad.PCB_MATRIX)


def xyz(x, u, z):
    return (M @ np.array([x, u, z, 1.]))[:3]


def bbox_gap(a, b):
    return math.sqrt(sum(max(0., a[i]-b[i+3], b[i]-a[i+3])**2 for i in range(3)))


def closest(legs, keepouts):
    """Use world AABBs only to prune. The final minimum is a CAD distance."""
    envelopes = [(k, o, cad.bounds(o)) for k, o in keepouts]
    best, label = math.inf, None
    for leg in legs:
        leg_box = cad.bounds(leg)
        for k, o, bounds in sorted(envelopes, key=lambda triple: bbox_gap(leg_box, triple[2])):
            if bbox_gap(leg_box, bounds) >= best:
                break
            d = nearest(leg, o)
            if d < best:
                best, label = d, k
    ensure(best > 0, "Intersection with "+str(label))
    return {"distance_mm": best, "witness": label}


def verify_exports(parts, leg):
    report = {}
    expected = {f"assembly/{k}.stl": v for k, v in parts.items()}
    expected.update({f"print/{k}.stl": [v] for k, v in cad.print_parts(leg).items()})
    pose = json.loads((ROOT/"assembly"/"assembly.json").read_text(encoding="utf-8"))
    ensure(np.allclose(pose["pcb_local_to_world_row_major"], M), "Stale PCB pose")
    for rel, originals in expected.items():
        mesh = trimesh.load_mesh(ROOT/rel, process=True)
        pieces = mesh.split(only_watertight=False, repair=False)
        ensure(len(pieces) == len(originals), f"Wrong connected component count in {rel}")
        ensure(all(p.is_volume and p.is_winding_consistent and p.is_watertight and p.volume > 0
                   for p in pieces), f"Non-solid mesh in {rel}")
        counts = np.bincount(mesh.edges_unique_inverse)
        ensure(np.all(counts == 2), f"Non-manifold STL edges in {rel}")
        model = m3d.Manifold(m3d.Mesh(mesh.vertices.astype("float32"), mesh.faces.astype("uint32")))
        ensure(model.status() == m3d.Error.NoError and not model.is_empty(), f"Mesh rejected: {rel}")
        ensure(np.min(mesh.area_faces) > 1e-10, f"Degenerate triangle in {rel}")
        solids = [props(o) for o in originals]
        exact_volume = sum(v for v, _ in solids)
        exact_cog = sum(v*c for v, c in solids)/exact_volume
        ensure(abs(mesh.volume-exact_volume)/exact_volume < 0.001, f"Volume mismatch {rel}")
        ensure(np.linalg.norm(mesh.center_mass-exact_cog) < .02, f"Center mismatch {rel}")
        if rel.startswith("print/"):
            ensure(abs(mesh.bounds[0][2]) < 1e-4, f"Print face is off the bed: {rel}")
        report[rel] = {
            "closed_solids": len(pieces), "triangles": len(mesh.faces),
            "min_max_edge_incidence": [int(counts.min()), int(counts.max())],
            "manifold3d": "NoError", "volume_mm3": mesh.volume,
            "cad_volume_mm3": exact_volume, "bbox_mm": mesh.bounds.tolist(),
            "sha256": digest(ROOT/rel),
        }
    for filename, n, volume in [
        ("leg-left", 1, report["print/leg-left.stl"]["cad_volume_mm3"]),
        ("leg-right", 1, report["print/leg-right.stl"]["cad_volume_mm3"]),
        ("fit-gauge-optional", 1, report["print/fit-gauge-optional.stl"]["cad_volume_mm3"]),
        ("stand-world", sum(len(k) for k in parts.values()),
         sum(v["cad_volume_mm3"] for k, v in report.items() if k.startswith("assembly/"))),
    ]:
        rel = f"cad/{filename}.step"
        reader = STEPControl_Reader()
        ensure(reader.ReadFile(str(ROOT/rel)) == IFSelect_RetDone, f"STEP read failure: {rel}")
        ensure(reader.TransferRoots() > 0, f"STEP import failed: {rel}")
        solid = reader.OneShape()
        pieces = list(cad.all_shapes(solid, TopAbs_SOLID))
        ensure(len(pieces) == n and all(BRepCheck_Analyzer(p).IsValid() for p in pieces),
               f"Invalid STEP solids in {rel}")
        measured = sum(props(p)[0] for p in pieces)
        ensure(abs(measured-volume)/volume < 0.0001, f"STEP volume mismatch: {rel}")
        report[rel] = {"valid_solids": n, "volume_mm3": measured, "sha256": digest(ROOT/rel)}
    print("STL mesh and STEP solid checks passed", flush=True)
    return report


def board_and_fit(profile):
    holes = [h for h in profile["plain"] if 3.15 <= h[-1] <= 3.25]
    ensure(len(holes) == 4, "Expected four 3.2 mm plain mounting holes")
    blank = cad.cylinder(cad.R_BOARD, 0, cad.PCB_T)
    offsets, margins = [], []
    for x, u in cad.MOUNTS:
        x0, y0, x1, y1, dia = min(holes, key=lambda d: math.hypot(x-d[0], u-d[1]))
        ensure((x0, y0) == (x1, y1), "Mounting hole is slotted")
        error = math.hypot(x-x0, u-y0)
        offsets.append(error)
        margins.append(dia/2-1.5-error)
        blank = cad.cut(blank, cad.shift(cad.cylinder(dia/2, -1, 3), x=x0, y=y0))
    ensure(min(margins) > 0.09, "M3 shank interferes with the PCB")
    ensure(abs(profile["pcb_bounds"][1][2] - cad.PCB_T) < .0001, "Board thickness mismatch")
    ensure(cad.WEB > 0 and cad.BORE_RADIUS > 1.5, "Invalid frame bore")
    threaded = cad.BOLT_L-(2*cad.WASHER+cad.PCB_T+cad.GAP+cad.WEB+cad.NUT_H)
    ensure(threaded > 0.5, "Nut engagement")
    span = 2*A-cad.WIDTH
    axial = span + 2*cad.SOCKET_DEPTH - cad.ROD_L
    min_engagement = cad.ROD_L-.5 - (span+.3) - (cad.SOCKET_DEPTH+.2)
    min_axial = span-.3 + 2*(cad.SOCKET_DEPTH-.2) - (cad.ROD_L+.5)
    ensure(min_engagement > 6 and min_axial > .5, "Rod length vs. socket depth")
    return world(blank), {
        "pcb_diameter_mm": cad.R_BOARD*2,
        "nominal_fab_thickness_mm": 1.6,
        "nut_projection_1p6_mm": threaded + cad.PCB_T - 1.6, "pcb_thickness_mm": cad.PCB_T,
        "measured_mount_holes_mm": [[h[0], h[1], h[-1]] for h in holes],
        "nominal_pitch_mm": 2*A, "max_axis_offset_mm": max(offsets),
        "min_pcb_shank_radial_gap_mm": min(margins),
        "printed_bore_radial_gap_mm": cad.BORE_RADIUS-1.5,
        "bolt_projection_past_nut_mm": threaded,
        "inner_face_spacing_mm": span, "rod_end_float_total_mm": axial,
        "rod_total_float_min_mm": min_axial, "rod_near_end_engagement_min_mm": min_engagement,
        "rod_socket_floor_mm": cad.WIDTH-cad.SOCKET_DEPTH,
    }


def overlap_check(parts, board):
    """Check every pair of installed solids including the nominal drilled PCB."""
    bodies = [(f"{k}[{i}]", o, cad.bounds(o)) for k, group in parts.items()
              for i, o in enumerate(group)]
    bodies.append(("pcb", board, cad.bounds(board)))
    checks = 0
    max_vol = 0.
    for (ka, a, ba), (kb, b, bb) in it.combinations(bodies, 2):
        if bbox_gap(ba, bb) > 1e-5:
            continue
        op = BRepAlgoAPI_Common(a, b)
        ensure(op.IsDone(), f"Failed intersection {ka} / {kb}")
        overlap = props(op.Shape())[0]
        checks += 1
        max_vol = max(max_vol, overlap)
        ensure(overlap < 1e-5, f"Interference {ka} / {kb}: {overlap} mm3")
    print("Internal B-rep intersections checked", checks, flush=True)
    return {"bodies": len(bodies), "pairs": math.comb(len(bodies), 2),
            "narrow_phase_pairs": checks, "largest_common_volume_mm3": max_vol}


def seating_check(parts, board):
    """Check intended touching surfaces as well as forbidden overlap volumes."""
    gaps = []
    for i, (x, _) in enumerate(cad.MOUNTS):
        frame = parts["legs"][int(x > 0)]
        chain = (parts["screws"][i], parts["front-washers"][i], board, parts["spacers"][i],
                 frame, parts["rear-washers"][i], parts["nuts"][i])
        gaps.extend(nearest(a, b) for a, b in zip(chain, chain[1:]))
        gaps.append(nearest(frame, parts["feet"][i]))
    gaps.extend(nearest(o, parts["ballast"][0]) for o in parts["legs"])
    ensure(max(gaps) < 1e-5, "Floating part in assembly")
    return {"intended_contacts": len(gaps), "max_unintended_gap_mm": max(gaps)}


def point_to_slot(x, y, slot):
    a, b, c, d, dia = slot
    dx, dy = c-a, d-b
    k = ((x-a)*dx+(y-b)*dy)/max(1e-20, dx*dx+dy*dy)
    k = min(1., max(0., k))
    return math.hypot(x-a-k*dx, y-b-k*dy)-dia/2


def cable_checks(parts, bodies):
    """Bound two example straight plugs, transitions and 90-degree bends.

    The first bend starts beyond each rigid strain relief at local coordinate
    135. Both cables leave toward local -Z. Conservative rectangular bounds
    enclose each entire tube, including its 3 mm jacket radius. The rigid
    plug is the external boot only, excluding the inserted metal tongue.
    """
    R, r, start, z = 60., 3., 135., 3.
    L, W, H = 55., 16., 10.
    ensure(R-r >= 46., "Verify sample cable bend radius")
    boxes = {}
    for key, axis in (("J1", 1), ("J4", 0)):
        lip = bodies[key][axis+3]
        ensure(lip > cad.R_BOARD and lip+L < start, "Recheck plug and bend position")
        def envelope(beg, end, half, low, high):
            if axis == 1:
                return [-half, beg, low, half, end, high]
            return [beg, -half, low, end, half, high]
        boxes[key] = {
            "boot": envelope(lip, lip+L, W/2, z-H/2, z+H/2),
            "straight": envelope(lip+L, start, r, z-r, z+r),
            "bend": envelope(start-r, start+R+r, r, z-R-r, z+r),
        }
    def all_gaps(key):
        bs = boxes[key]
        return min(bbox_gap(b, q) for b in bs.values() for k, q in bodies.items() if k != key)
    zones = [o for group in parts.values() for o in group]
    inter = min(bbox_gap(a, b) for a in boxes["J1"].values() for b in boxes["J4"].values())
    ensure(inter > 0., "Crossing cable volumes")
    result = {
        "limits": "Test envelope only. No shell tolerance, plug insertion depth, cable stiffness, flex endurance, hand access or cable past the first bend.",
        "local_mm": boxes, "plug_LWH_mm": [L, W, H], "cable_OD_mm": 2*r,
        "centerline_R_mm": R, "inner_R_mm": R-r, "axial_start_mm": start,
        "bend_degrees_toward_minus_Z": 90, "pair_gap_lower_bound_mm": inter,
    }
    for key, axis in (("J1", 1), ("J4", 0)):
        zones_world = [world(cad.box(*b)) for b in boxes[key].values()]
        coords = np.array([cad.bounds(q) for q in zones_world])
        bounds = np.r_[coords[:, :3].min(axis=0), coords[:, 3:].max(axis=0)]
        edge = min(b[axis] for b in boxes[key].values()) - cad.R_BOARD
        frame = min(nearest(o, b) for o in zones for b in zones_world)
        other = all_gaps(key)
        ensure(min(edge, other, frame, bounds[2]) > 0., "Cable interference: "+key)
        result[key] = {
            "world_aabb_mm": bounds.tolist(), "table_gap_min_mm": bounds[2],
            "nominal_board_edge_gap_mm": edge, "other_components_gap_min_mm": other,
            "stand_gap_min_mm": frame, "straight_after_boot_mm": start-boxes[key]["boot"][axis+3],
        }
    return result



def clearance_check(parts, board, profile):
    legs = parts["legs"]+parts["feet"]+parts["ballast"]
    bodies = dict(profile["body_boxes"])
    nominal_u7 = bodies["U7"]
    ux, uy = ((nominal_u7[i]+nominal_u7[i+3])/2 for i in (0, 1))
    ensure(abs(ux+26.55)<.002 and abs(uy-33.4)<.002, "Unexpected U7 center")
    # BMP581 Table 3 maximum body sizes, mm. Assembly tolerances are separate.
    bodies["U7"] = [ux-1.05,uy-1.05,cad.PCB_T,ux+1.05,uy+1.05,cad.PCB_T+.8]
    sep_u7 = min((bbox_gap(b,bodies["U7"]),k) for k,b in bodies.items() if k!="U7")
    ensure(sep_u7[0] > 0, "Check BMP581 body against "+sep_u7[1])
    components = [(k, world(cad.box(*b))) for k, b in bodies.items()]
    ensure(len(components) == 255 and all(k in bodies for k in ("U6", "U7", "U10", "J4", "J5", "U13", "U14", "U15")), "Check Rev.C part list")
    # Both terminal states of the IR assembly are checked. The nominal OLED
    # module is an assumed envelope, with its underside above header J2.
    formed = {
        "U10_formed": [25.2, -35.10, cad.PCB_T, 31.8, -20.525, cad.PCB_T+6.8],
        "OLED": [-13.5, .5, cad.PCB_T+9.034, 13.5, 27.5, cad.PCB_T+15],
    }
    ensure(bodies["J2"][5] <= formed["OLED"][2], "Header taller than screen datum")
    ensure(bbox_gap(formed["OLED"], formed["U10_formed"]) > 0., "Receiver touches display")
    for x in (25.96, 28.50, 31.04):
        ensure(any(math.hypot(d[0]-x, d[1]+34.35) < .002 and d[:2] == d[2:4]
                   and abs(d[4]-1) < .001 for d in profile["through"]),
               "Wrong plated through hole for the receiver")
    refvol = [(k,world(cad.box(*b))) for k,b in formed.items()]
    separation = min((bbox_gap(b,b2),k) for k,b in bodies.items() if k!="U10"
                     for b2 in [formed["U10_formed"]])
    ensure(separation[0] > 0., "Bent receiver conflicts with "+separation[1])
    display_gap = min((bbox_gap(b,formed["OLED"]),k) for k,b in bodies.items() if k!="J2")
    ensure(display_gap[0] > 0., "Display conflicts with "+display_gap[1])

    drilled = profile["through"] + [d for d in profile["plain"] if d[-1] < 3.15]
    leads = []
    for a, b, c, d, diameter in drilled:
        if diameter < .5:
            continue
        r = diameter/2+.7
        leads.append((f"drill {a},{b}", world(cad.box(min(a, c)-r, min(b, d)-r, -4,
                                                   max(a, c)+r, max(b, d)+r, 0))))
    # These boxes are reserved for access. They are deliberately wider than
    # the connector and rear test points and are checked against the frame.
    access = {
        "USB-C": cad.box(-10, 74, -6, 10, 135, 12),
        "J4_USB-C": cad.box(74, -10, -6, 135, 10, 12),
        "rear_probe": cad.box(-19, 55, -35, 19, 72, 0),
    }
    # J5 approaches from the front, along the board normal.
    ports=profile["J5_pins"]
    labels="GND PROBE_A PROBE_B GND SQUARE SMOOTH".split()
    for i,name in enumerate(labels):
        x,y,net=ports[str(i+1)]
        ensure(net==name and abs(x+39.35)<.003 and abs(y+13+i*2.54)<.003,"Check J5 pin order")
        ensure(any(math.hypot(d[0]-x,d[1]-y)<.003 and d[:2]==d[2:4] and abs(d[4]-1.20)<.0001 for d in profile["through"]),"Check J5 plated holes")
    j5 = bodies["J5"]
    ensure(max(abs(x-y) for x,y in zip(j5,[-40.62,-26.97,cad.PCB_T-3,-38.08,-11.73,cad.PCB_T+8.54]))<.01,"Check header dimensions")
    plug = [-40.95,-27.35,cad.PCB_T+2.54,-37.75,-11.35,40.]
    fingers = [-46.85,-31.85,12.,-31.85,-6.85,50.]
    j5_clearance={}
    for port,box in (("J5_socket",plug),("J5_access",fingers)):
        other=[(bbox_gap(box,q),k)for k,q in {**bodies,**formed}.items() if k!="J5"]
        dist,limiting=min(other)
        ensure(dist>0,port+" blocked by "+limiting)
        access[port]=cad.box(*box)
        j5_clearance[port]={"box_board_mm":box,"other_body_gap_mm":dist,"closest_body":limiting,
                            "minimum_table_height_mm":cad.bounds(world(access[port]))[2]}
        ensure(j5_clearance[port]["minimum_table_height_mm"]>0,"J5 approach touches table")
    probes = profile["rear_probe_pads"]
    ensure({k: v["net"] for k, v in probes.items()} ==
           {"TP1": "V5P", "TP2": "GND", "TP3": "VBUS", "TP4": "V3V3"},
           "Check the rear test contacts on Rev.C")
    for pin, pad in probes.items():
        r = pad["diameter"]/2 + 1
        x, y = pad["x"], pad["y"]
        ensure(pad["layer"] == 2 and abs(x)+r <= 19 and 55+r <= y <= 72-r,
               f"Check access to rear test contact {pin}")
        access["probe_"+pin] = cad.box(x-r, y-r, -35, x+r, y+r, 0)
    j = bodies["J4"]
    ensure(-10 < j[1] < j[4] < 10 and j[0] < 74 < j[3] and -6 < j[2] < j[5] < 12,
           "J4 is outside its east-facing approach corridor")
    j = bodies["J1"]
    ensure(-10 < j[0] < j[3] < 10 and j[1] < 74 < j[4] and -6 < j[2] < j[5] < 12,
           "Check the reserved USB-C zone")
    tools = []
    for x, u in cad.MOUNTS:
        xs = sorted([x-math.copysign(6.5, x), x+math.copysign(60, x)])
        d = cad.GAP+cad.WEB
        tools.append((f"wrench {x},{u}", world(cad.box(xs[0], u-6.5, -d-4.4,
                                                       xs[1], u+6.5, -d-.4))))
    # Smallest XY clearance of a screw axis to any conservative body box.
    # All head, nut, spacer and washer sections lie within a 3.5 mm radius.
    def planar_clearance(x, u, b):
        return math.hypot(max(0., b[0]-x, x-b[3]), max(0., b[1]-u, u-b[4]))
    k, axis_clearance = min(((k, planar_clearance(x, u, box))
                             for x, u in cad.MOUNTS for k, box in bodies.items()), key=lambda v: v[1])
    drill_clearance = min(point_to_slot(x, u, d) for x, u in cad.MOUNTS for d in drilled)
    solder_clearance = min(point_to_slot(x, u, d) for x, u in cad.MOUNTS
                           for d in drilled if d[-1] >= .5) - .7 - 3.5
    visible = world(cad.cylinder(cad.R_BOARD, 0, 150))
    # Conservatively reserve a full disk above the front face, along the normal.
    clearance = {
        "checked_component_boxes": len(components),
        "J5_access": j5_clearance,
        "J5_pins": ports,
        "BMP581_worst_case_box": bodies["U7"],
        "BMP581_worst_case_clearance_mm": sep_u7[0],
        "BMP581_worst_case_closest": sep_u7[1],
        "J2_assumed_underside_margin_above_max_housing_mm": formed["OLED"][2]-cad.PCB_T-8.65,
        "two_USB_cables": cable_checks(parts, bodies),
        "alternate_component_boxes": formed,
        "formed_IR_body_gap_mm": separation[0],
        "formed_IR_closest": separation[1],
        "assumed_OLED_body_gap_mm": display_gap[0],
        "assumed_OLED_closest": display_gap[1],
        "frame_to_optional_assembly": closest(legs,refvol),

        "rear_probe_pads": profile["rear_probe_pads"],
        "checked_drills": len(drilled),
        "solder_keepouts": len(leads),
        "pcb_edge_to_table_mm": cad.HEIGHT-cad.R_BOARD*cad.C,
        "min_body_to_table_mm": min(cad.bounds(o)[2] for _, o in components),
        "frame_to_board_mm": min(nearest(o, board) for o in legs),
        "rod_to_board_mm": nearest(parts["ballast"][0], board),
        "frame_to_front_view_cylinder_mm": min(nearest(o, visible) for o in legs),
        "frame_to_components": closest(legs, components),
        "frame_to_4mm_solder_boxes": closest(legs, leads),
        "frame_to_wrench_boxes": closest(legs, tools),
        "front_washer_to_any_body_xy_mm": axis_clearance-3.5,
        "closest_component_to_mount": k,
        "driver_8mm_to_any_body_xy_mm": axis_clearance-4,
        "front_washer_to_other_drill_xy_mm": drill_clearance-3.5,
        "spacer_to_other_drill_xy_mm": drill_clearance-3,
        "hardware_to_lead_discs_xy_mm": solder_clearance,
        "front_washer_to_edge_mm": cad.R_BOARD-math.hypot(A, A)-3.5,
    }
    for name, obj in access.items():
        zones = [o for v in parts.values() for o in v]
        clearance[name+"_to_stand_mm"] = min(nearest(o, world(obj)) for o in zones)
    for item in ("frame_to_components", "frame_to_4mm_solder_boxes",
                 "frame_to_wrench_boxes", "frame_to_optional_assembly"):
        ensure(clearance[item]["distance_mm"] > 0, "Failed clearance "+item)
    for key, val in clearance.items():
        if key.endswith("_mm"):
            ensure(val > 0, "Failed clearance "+key)
    print("Component envelopes, tools and cable access checked", flush=True)
    return clearance


def stability(parts, profile, weighted):
    # g / cm^3. These material estimates are used only for hardware mass.
    rho = dict(screws=7.8, nuts=7.8, spacers=1.15, feet=1.15,
               **{"front-washers": 1.15, "rear-washers": 7.8})
    physical = []
    for name, density in rho.items():
        for obj in parts[name]:
            v, p = props(obj)
            physical.append((v*density/1000, p))
    mass_fittings = sum(m for m, _ in physical)
    fittings_center = sum(m*p for m, p in physical)/mass_fittings
    leg_centers = [props(o)[1] for o in parts["legs"]]
    # Use foot centers inset by another 0.5 mm for installation tolerance.
    # All four must touch the same flat surface and remain in static friction.
    yf, yr = cad.FOOT_CENTERS[0]+.5, cad.FOOT_CENTERS[1]-.5
    x_limit = A-.5
    switches = [profile["body_boxes"]["SW"+str(i)] for i in (1, 2, 3)]
    ensure(len(profile["switches"]) == 3 and set(profile["switches"].values()) == {"PTS645SL43-2LFS"},
           "Review the switch force before continuing")
    press_centers = [xyz((b[0]+b[3])/2, (b[1]+b[4])/2, b[5]) for b in switches]
    # Littelfuse PTS645SL43-2 LFS, Y97HT21A1EAFP. Datasheet pages 2 and 9.
    # Include 1.75 mm actuator radius + 0.25 mm alignment at its upper edge.
    max_force, factor = 1.3+.3, 1.20
    center_lever = max(p[2]*cad.C - (yr-p[1])*cad.S for p in press_centers)
    press_lever = center_lever + 2.
    horizontal_lever = max(p[2] for p in press_centers) + 2*cad.C
    ensure(press_lever > 0, "Invalid switch moment arm")

    def evaluate(board_g, bx, by, bz, left_g, right_g, lx, ly, lz, fittings_scale,
                 rod_g=0., rx=0., ry=0., rz=0.):
        offset = np.array([lx, ly, lz])
        items = [(board_g, xyz(bx, by, bz)), (left_g, leg_centers[0]+offset),
                 (right_g, leg_centers[1]+offset), (mass_fittings*fittings_scale, fittings_center)]
        if rod_g:
            items.append((rod_g, np.array([rx, ry, rz])))
        total = sum(m for m, _ in items)
        x, y, z = sum(m*p for m, p in items)/total
        load = g*total/1000
        front, rear, side = y-yf, yr-y, x_limit-abs(x)
        ensure(min(front, rear, side) > 0., "Center of mass outside foot centers")
        return {
            "mass_g": total, "X_mm": x, "Y_mm": y, "Z_mm": z,
            "front_margin_mm": front, "rear_margin_mm": rear, "side_margin_mm": side,
            "front_tilt_deg": math.degrees(math.atan(front/z)),
            "rear_tilt_deg": math.degrees(math.atan(rear/z)),
            "side_tilt_deg": math.degrees(math.atan(side/z)),
            "rear_restore_N_mm": rear*load,
            "normal_center_button_tip_N": rear*load/center_lever,
            "normal_button_tip_N": rear*load/press_lever,
            "horizontal_button_tip_N": rear*load/horizontal_lever,
            "horizontal_tip_resolved_along_actuator_N": rear*load*cad.C/horizontal_lever,
            "normal_max_force_margin_factor": rear*load/press_lever/max_force,
            "horizontal_max_force_margin_factor": rear*load*cad.C/horizontal_lever/max_force,
            "mu_needed_at_max_normal": max_force*cad.C/(load+max_force*cad.S),
            "mu_needed_at_target_normal": factor*max_force*cad.C/(load+factor*max_force*cad.S),
            "mu_needed_at_max_horizontal": max_force/(cad.C*load),
            "rear_tug_at_160mm_N": rear*load/160,
            "side_tug_at_100mm_N": side*load/100,
            "forward_tug_at_160mm_N": front*load/160,
            "rear_tug_at_8mm_N": rear*load/8,
        }

    # These are sensitivity assumptions, not measured masses or actuation force.
    nominal = (95, 0, 3, 3.5, 34, 34, 0, 0, 0, 1)
    inputs = {
        "board_and_components_g": [55, 150], "board_x_mm": [-10, 10],
        "board_y_mm": [-15, 15], "board_z_mm": [0, 10],
        "left_leg_g": [20, 50], "right_leg_g": [20, 50],
        "combined_leg_center_offset_x_mm": [-1, 1],
        "combined_leg_center_offset_y_mm": [-5, 5],
        "combined_leg_center_offset_z_mm": [-5, 5],
        "fittings_scale": [.8, 1.2],
    }
    if weighted:
        rod_volume = props(parts["ballast"][0])[0]
        nominal += (rod_volume*7.85/1000, 0., cad.SOCKET_Y, cad.ROD_Z)
        inputs.update(rod_mass_g=[60, 64], rod_x_mm=[-2, 2],
                      rod_y_mm=[cad.SOCKET_Y-.5, cad.SOCKET_Y+.5],
                      rod_z_mm=[cad.SOCKET_Z-.5, cad.SOCKET_Z+.5])
    cases = [evaluate(*p) for p in it.product(*inputs.values())]
    ensure(min(c["normal_max_force_margin_factor"] for c in cases) >= factor,
           "Insufficient normal pressing margin")
    if weighted:
        ensure(min(c["horizontal_max_force_margin_factor"] for c in cases) >= factor,
               "Insufficient horizontal pressing margin with installed ballast")
    return {
        "assumptions_interval": inputs,
        "nominal_assumptions": dict(zip(inputs, nominal)),
        "corner_cases": len(cases),
        "effective_support_rectangle_mm": [-x_limit, yf, x_limit, yr],
        "nominal_sole_extents_mm": [-A-cad.FOOT_X/2, cad.FOOT_CENTERS[0]-cad.FOOT_Y/2,
                                    A+cad.FOOT_X/2, cad.FOOT_CENTERS[1]+cad.FOOT_Y/2],
        "leg_uniform_centers_world_mm": [p.tolist() for p in leg_centers],
        "hardware_nominal_g": mass_fittings,
        "hardware_density_g_cm3": rho,
        "hardware_center_world_mm": fittings_center.tolist(),
        "switch_part": "PTS645SL43-2 LFS (Y97HT21A1EAFP)",
        "switch_spec_max_N": max_force, "design_target_N": max_force*factor,
        "switch_normal_moment_arm_mm": press_lever, "switch_horizontal_moment_arm_mm": horizontal_lever,
        "nominal": evaluate(*nominal),
        "min_max": {k: [min(c[k] for c in cases), max(c[k] for c in cases)] for k in cases[0]},
    }


def rounded(v):
    if isinstance(v, dict):
        return {k: rounded(item) for k, item in v.items()}
    if isinstance(v, (list, tuple)):
        return [rounded(item) for item in v]
    if isinstance(v, (float, np.floating)):
        return round(float(v), 8)
    if isinstance(v, np.integer):
        return int(v)
    return v


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hull", type=Path)
    ap.add_argument("--drills", type=Path)
    ap.add_argument("--snapshot", type=Path)
    args = ap.parse_args()
    ensure(bool(args.hull) == bool(args.drills) == bool(args.snapshot),
           "Supply --hull, --drills and --snapshot together or use the archive")
    profile = load_profile(args.hull, args.drills, args.snapshot)
    leg = cad.rail()
    parts = cad.assembly(leg)
    board, fit = board_and_fit(profile)
    result = {
        "project": "ORBIT / 60 LAB Rev.C", "status": "CAD and static analysis only. No physical print or load test.",
        "source_sha256": profile["source_sha256"], "archive_sha256": digest(PROFILE),
        "fit": fit,
        "exports": verify_exports(parts, leg),
        "intersection_check": overlap_check(parts, board),
        "seating_check": seating_check(parts, board),
        "clearance": clearance_check(parts, board, profile),
        "stability_unweighted": stability(parts, profile, False),
        "stability_weighted": stability(parts, profile, True),
    }
    path = ROOT/"verification.json"
    path.write_text(json.dumps(rounded(result), indent=2)+"\n", encoding="utf-8")
    print("All modeled checks passed. See verification.json for assumptions and results.")


if __name__ == "__main__":
    main()
