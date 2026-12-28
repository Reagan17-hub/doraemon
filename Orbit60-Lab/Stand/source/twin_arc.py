"""ORBIT / 60 LAB Rev.C twin side frames, dimensions in millimetres.

Run with Python 3.12 + cadquery-ocp-novtk. Layout is in desk coordinates.
x = right, y = rear, z = up. PCB-local Z points out of the illuminated face.
This is a prototype. Check the fit coupon and hardware against the actual board.
"""
from pathlib import Path
from math import sin, cos, radians, sqrt, pi
import json

from OCP.gp import gp_Pnt, gp_Vec, gp_Ax2, gp_Dir, gp_Trsf
from OCP.Geom import Geom_BezierCurve
from OCP.GC import GC_MakeArcOfCircle
from OCP.TColgp import TColgp_Array1OfPnt
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound, TopoDS
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire,
                               BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform)
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism,
                            BRepPrimAPI_MakeBox)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.StlAPI import StlAPI_Writer
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone

ROOT = Path(__file__).resolve().parents[1]
# Interface dimensions. Changing the lean also changes the Bezier tangencies.
# Check the new shape and assembly with verify.py after editing.
LEAN = 15.0
HEIGHT = 84.0
HALF_PITCH = 47.3762
PCB_T = 1.55842
R_BOARD = 75.0
GAP = 12.0
WEB = 7.0
WIDTH = 13.0
BORE_RADIUS = 1.90
EDGE = 0.70
TOP = 51.5
SOLE = 1.0
FOOT_CENTERS = (-27.0, 83.0)
FOOT_X, FOOT_Y = 10.0, 14.0
SOCKET_Y, SOCKET_Z = -4.0, 11.3
SOCKET_R, SOCKET_DEPTH = 5.30, 10.25
ROD_R, ROD_L = 5.0, 100.0
ROD_Z = SOCKET_Z-(SOCKET_R-ROD_R)
WASHER = 0.50
BOLT_L = 25.0
NUT_H = 2.4
HEAD_H = 3.0
S, C = sin(radians(LEAN)), cos(radians(LEAN))
A = HALF_PITCH
MOUNTS = [(x, u) for x in (-A, A) for u in (-A, A)]
PCB_MATRIX = [[1, 0, 0, 0], [0, S, -C, 0], [0, C, S, HEIGHT], [0, 0, 0, 1]]


def back(u, d):
    """Board vertical coordinate u, distance d behind PCB to desk Y,Z."""
    return S*u + C*d, HEIGHT + C*u - S*d


def move(shape, matrix):
    t = gp_Trsf()
    t.SetValues(*(v for row in matrix[:3] for v in row))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def shift(shape, x=0, y=0, z=0):
    return move(shape, [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z]])


def bounds(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return b.Get()


def all_shapes(shape, kind):
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        yield exp.Current()
        exp.Next()


def check(shape, name):
    if shape.IsNull() or not BRepCheck_Analyzer(shape).IsValid():
        raise ValueError(f"Open CASCADE: invalid B-rep ({name})")
    return shape


def group(shapes):
    builder, compound = BRep_Builder(), TopoDS_Compound()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def cylinder(r, low, high):
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(0, 0, low), gp_Dir(0, 0, 1)), r, high-low).Shape()


def across(r, y, z, low, high):
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(low, y, z), gp_Dir(1, 0, 0)), r, high-low).Shape()


def mirror(solid):
    return move(solid, [[-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]])


def box(x0, y0, z0, x1, y1, z1):
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def cut(base, tool):
    op = BRepAlgoAPI_Cut(base, tool)
    if not op.IsDone():
        raise ValueError("Failed Boolean cut")
    return op.Shape()


def poly_prism(first, pieces, plane, vector):
    """A closed planar contour. Each piece is a line, circular arc or cubic."""
    wire = BRepBuilderAPI_MakeWire()
    now = first
    for piece in pieces:
        pts = [gp_Pnt(*plane(*p)) for p in (now, *piece)]
        if len(pts) == 2:
            edge = BRepBuilderAPI_MakeEdge(*pts)
        elif len(pts) == 3:
            edge = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(*pts).Value())
        else:
            poles = TColgp_Array1OfPnt(1, len(pts))
            for i, p in enumerate(pts, 1):
                poles.SetValue(i, p)
            edge = BRepBuilderAPI_MakeEdge(Geom_BezierCurve(poles))
        wire.Add(edge.Edge())
        now = piece[-1]
    assert now == first
    if not wire.IsDone():
        raise ValueError("Wire is open")
    face = BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(*vector)).Shape()


def side(first, pieces, extra=0):
    return poly_prism(first, pieces, lambda y, z: (-WIDTH/2-extra, y, z),
                      (WIDTH+2*extra, 0, 0))


def soften(solid):
    """Equal-distance chamfers on the two flat print faces."""
    ch = BRepFilletAPI_MakeChamfer(solid)
    for raw in all_shapes(solid, TopAbs_EDGE):
        edge = TopoDS.Edge_s(raw)
        curve = BRepAdaptor_Curve(edge)
        a, b = (curve.Value(t).X() for t in (curve.FirstParameter(), curve.LastParameter()))
        if abs(a-b) < 1e-6 and abs(abs(a)-WIDTH/2) < 1e-6 and ch.Contour(edge) == 0:
            ch.Add(EDGE, edge)
    ch.Build()
    if not ch.IsDone():
        raise ValueError("Chamfer build failed")
    return check(ch.Shape(), "side chamfers")


def bore(u):
    """Horizontal M3 clearance with tangent 45-degree roofs on both sides.

    In this section x is vertical on the print bed. A round gauge of diameter
    2*BORE_RADIUS fits between the tangent arcs. The roof tips are wider.
    """
    r = BORE_RADIUS
    t = r/sqrt(2)
    top = (2*t, 0)
    return poly_prism(top, [
        [(t, t)], [(0, r), (-t, t)], [(-2*t, 0)],
        [(-t, -t)], [(0, -r), (t, -t)], [top]],
        lambda x, du: (x, *back(u+du, GAP-1)), (0, (WEB+2)*C, -(WEB+2)*S))


def rail(coupon=False):
    front = lambda u: back(u, GAP)
    seat = lambda u: back(u, GAP+WEB)
    cap = back(TOP+WEB/2, GAP+WEB/2)
    if coupon:
        lower = back(-TOP-WEB/2, GAP+WEB/2)
        socket_y, socket_z = back(0, GAP+8)
        solid = side(front(-TOP), [[front(TOP)], [cap, seat(TOP)],
                                   [seat(8.5)], [back(8.5, GAP+16)],
                                   [back(-8.5, GAP+16)], [seat(-8.5)],
                                   [seat(-TOP)], [lower, front(-TOP)]])
    else:
        socket_y, socket_z = SOCKET_Y, SOCKET_Z
        # Two flat contact lands, a lifted sole, a rounded toe and a swept heel.
        start = (-35, SOLE)
        solid = side(start, [
            [(-19, SOLE)],
            [(-13, SOLE), (-12, SOLE+1.8), (-5, SOLE+1.8)],
            [(43, SOLE+1.8)],
            [(50, SOLE+1.8), (51, SOLE), (58, SOLE)],
            [(91, SOLE)], [(95.2, SOLE+4.2), (91, SOLE+8.4)],
            [(75, SOLE+8.4), (65.12, 12.2), (63.2, 26.0)],
            [(53.6, 95.0), seat(29), seat(38)],
            [seat(TOP)], [cap, front(TOP)], [front(-58)],
            [front(-64), (-22, SOLE+8.4), (-35, SOLE+8.4)],
            [(-39.2, SOLE+4.2), start],
        ])
        # The gap behind each straight seat admits a thin wrench from the side.
        opening = side(seat(-55), [
            [seat(18)], [seat(24), (28.6, 101.5), (31.2, 95.0)],
            [(39.2, 75), (47.7, 58.5), (52.5, 24)],
            [(53.7, 15.375), (50.5, 12.7), (43.8, 12.7)],
            [(10, 12.7)], [(2.0, 12.7), seat(-61), seat(-55)]], 1)
        solid = cut(solid, opening)
        # A 12 x 4 mm round-ended lacing slot. Route soft ties through this,
        # without pinching a USB cable between the frame and the tabletop.
        strap = side((56, 6), [[(64, 6)], [(66, 8), (64, 10)],
                              [(56, 10)], [(54, 8), (56, 6)]], 1)
        solid = cut(solid, strap)
    solid = soften(solid)
    solid = cut(solid, across(SOCKET_R, socket_y, socket_z, WIDTH/2-SOCKET_DEPTH, WIDTH/2+1))
    for u in (-A, A):
        solid = cut(solid, bore(u))
    if len(list(all_shapes(solid, TopAbs_SOLID))) != 1:
        raise ValueError("Side frame must be a single solid")
    return check(solid, "fit gauge" if coupon else "rail")


def bed_part(solid, right=False):
    # Print both inner sockets facing up. The finished outer face lies flat.
    _, ymin, zmin, _, ymax, _ = bounds(solid)
    if right:
        return move(solid, [[0, -1, 0, ymax], [0, 0, 1, -zmin], [-1, 0, 0, WIDTH/2]])
    return move(solid, [[0, 1, 0, -ymin], [0, 0, 1, -zmin], [1, 0, 0, WIDTH/2]])


def print_parts(leg):
    return {"leg-left": bed_part(leg), "leg-right": bed_part(mirror(leg), True),
            "fit-gauge-optional": bed_part(rail(True))}


def regular_prism(across_flats, lo, hi):
    r = across_flats/sqrt(3)
    v = [(r*cos(pi*i/3), r*sin(pi*i/3)) for i in range(6)]
    return poly_prism(v[0], [[p] for p in v[1:] + v[:1]],
                      lambda x, y: (x, y, lo), (0, 0, hi-lo))


def ring(od, inner, lo, hi):
    return cut(cylinder(od/2, lo, hi), cylinder(inner/2, lo-1, hi+1))


def fasteners():
    """Smooth hardware envelopes in board coordinates. No printed threads."""
    z = PCB_T + WASHER
    bolt = BRepAlgoAPI_Fuse(cylinder(1.5, z-BOLT_L, z),
                            cylinder(2.75, z, z+HEAD_H)).Shape()
    bolt = cut(bolt, regular_prism(2.5, z+HEAD_H-1.45, z+HEAD_H+1))
    seat = -GAP-WEB
    nut = cut(regular_prism(5.5, seat-WASHER-NUT_H, seat-WASHER),
              cylinder(1.51, seat-5, seat))
    return {
        "screws": bolt,
        "front-washers": ring(7, 3.2, PCB_T, z),
        "spacers": ring(6, 3.4, -GAP, 0),
        "rear-washers": ring(7, 3.2, seat-WASHER, seat),
        "nuts": nut,
    }


def assembly(leg):
    """List of B-reps for each distinct material and feature in desk axes."""
    result = {"legs": [shift(leg, x=-A), shift(mirror(leg), x=A)],
              "ballast": [across(ROD_R, SOCKET_Y, ROD_Z, -ROD_L/2, ROD_L/2)]}
    for name, part in fasteners().items():
        result[name] = [move(shift(part, x=x, y=u), PCB_MATRIX) for x, u in MOUNTS]
    result["feet"] = [box(x-FOOT_X/2, y-FOOT_Y/2, 0, x+FOOT_X/2, y+FOOT_Y/2, SOLE)
                      for x in (-A, A) for y in FOOT_CENTERS]
    return result


def write_stl(shape, path):
    mesh = BRepMesh_IncrementalMesh(shape, 0.018, False, 0.065, False)
    if not mesh.IsDone():
        raise ValueError("Meshing failed")
    out = StlAPI_Writer()
    out.ASCIIMode = False
    if not out.Write(shape, str(path)):
        raise ValueError(f"Cannot write {path.name}")


def write_step(shape, path):
    out = STEPControl_Writer()
    if out.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone:
        raise ValueError("STEP transfer failed")
    if out.Write(str(path)) != IFSelect_RetDone:
        raise ValueError("STEP write failed")


def main():
    for name in ("print", "assembly", "cad"):
        (ROOT/name).mkdir(exist_ok=True)
    leg = rail()
    parts = assembly(leg)
    for stem, oriented in print_parts(leg).items():
        write_stl(oriented, ROOT/"print"/(stem+".stl"))
        write_step(oriented, ROOT/"cad"/(stem+".step"))
    for name, solids in parts.items():
        compound = check(group(solids), name)
        write_stl(compound, ROOT/"assembly"/(name+".stl"))
    full = group([s for group_list in parts.values() for s in group_list])
    write_step(full, ROOT/"cad"/"stand-world.step")
    metadata = {
        "project": "ORBIT / 60 LAB Rev.C", "units": "mm", "axes": {"X": "right", "Y": "rear", "Z": "up"},
        "table_z": 0, "lean_from_vertical_deg": LEAN,
        "pcb_local_to_world_row_major": PCB_MATRIX,
        "pcb_local_bottom_center_mm": [0, 0, 0],
        "pcb_world_bottom_center_mm": [0, 0, HEIGHT],
        "pcb_local_mount_centers_mm": MOUNTS,
        "pcb_included": False,
        "stand_stls_already_in_world_mm": {name+".stl": len(p) for name, p in parts.items()},
        "print_stl": ["../print/leg-left.stl", "../print/leg-right.stl"],
        "copies_each": 1,
        "optional_steel_rod": {"stl": "ballast.stl", "center": [0, SOCKET_Y, ROD_Z],
                               "diameter_mm": 2*ROD_R, "length_mm": ROD_L},
        "foot_centers_world_mm": [[x, y, SOLE/2] for x in (-A, A) for y in FOOT_CENTERS],
    }
    (ROOT/"assembly"/"assembly.json").write_text(json.dumps(metadata, indent=2)+"\n", encoding="utf-8")
    print("Built", sum(len(g) for g in parts.values()), "solids in desk coordinates")


if __name__ == "__main__":
    main()
