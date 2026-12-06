// ============================================================================
// Parametric 3D-Printable Enclosure — ESP32-S3 E-Paper Desk Widget
// Generated automatically by eda-concept-to-fab (`enclosure_scad_gen.py`)
// ============================================================================

PART = "assembly"; // Options: "assembly", "base", "lid"

BOARD_W      = 70.00;
BOARD_H      = 50.00;
PCB_THICK    = 1.60;
WALL         = 2.20;
CLEARANCE    = 0.60;
STANDOFF_H   = 4.50;
INNER_H      = 14.00;
CORNER_R     = 3.00;
LIP_H        = 2.00;
LIP_GAP      = 0.25;
$fn          = 40;

outer_w = BOARD_W + 2 * (WALL + CLEARANCE);
outer_d = BOARD_H + 2 * (WALL + CLEARANCE);
outer_h = WALL + INNER_H;
pcb_ox  = WALL + CLEARANCE;
pcb_oy  = WALL + CLEARANCE;
port_z  = WALL + STANDOFF_H + PCB_THICK - 0.4;

MOUNT_HOLES = [
    [4.0, 4.0, 2.5], // Boss 1
    [66.0, 4.0, 2.5], // Boss 2
    [4.0, 46.0, 2.5], // Boss 3
    [66.0, 46.0, 2.5], // Boss 4
];

module rounded_box(w, d, h, r) {
  hull() {
    for (x = [r, w - r], y = [r, d - r])
      translate([x, y, 0]) cylinder(h = h, r = r);
  }
}

module base_shell() {
  difference() {
    union() {
      // Outer shell minus cavity
      difference() {
        rounded_box(outer_w, outer_d, outer_h, CORNER_R);
        translate([WALL, WALL, WALL])
          rounded_box(outer_w - 2*WALL, outer_d - 2*WALL, INNER_H + 1.0, max(1.0, CORNER_R - WALL));
      }
      // Internal PCB mounting standoffs
      for (h = MOUNT_HOLES) {
        translate([pcb_ox + h[0], pcb_oy + h[1], WALL])
          cylinder(h = STANDOFF_H, d = h[2] + 3.2);
      }
    }
    // Screw pilot holes in standoffs
    for (h = MOUNT_HOLES) {
      translate([pcb_ox + h[0], pcb_oy + h[1], WALL + 0.8])
        cylinder(h = STANDOFF_H + 1.0, d = max(1.8, h[2] - 0.3));
    }
    // J1 (USB-C) on TOP wall
    translate([pcb_ox + 35.0 - 5.50, outer_d - WALL - CLEARANCE - 1.5, port_z])
      cube([11.00, WALL + CLEARANCE + 2.0, 4.80]);
  }
}

module lid_shell() {
  difference() {
    union() {
      rounded_box(outer_w, outer_d, WALL, CORNER_R);
      // Snap-fit inner alignment lip
      translate([WALL + LIP_GAP, WALL + LIP_GAP, WALL])
        difference() {
          rounded_box(outer_w - 2*(WALL + LIP_GAP), outer_d - 2*(WALL + LIP_GAP), LIP_H, max(0.8, CORNER_R - WALL));
          translate([1.4, 1.4, -0.5])
            rounded_box(outer_w - 2*(WALL + LIP_GAP + 1.4), outer_d - 2*(WALL + LIP_GAP + 1.4), LIP_H + 1.0, max(0.5, CORNER_R - WALL - 1.4));
        }
    }
    // Auto-detected Display Viewing Window
    translate([(outer_w - 47.6)/2, (outer_d - 31.0)/2, -0.5])
      cube([47.6, 31.0, WALL + 2.0]);
    // Acoustic Vent Grille for Buzzer
    for (i = [-2:2])
      translate([outer_w - WALL - 12 + i*2.2, outer_d/2 - 5, -0.5])
        cube([1.1, 10.0, WALL + 2.0]);
  }
}

if (PART == "base") {
  base_shell();
} else if (PART == "lid") {
  lid_shell();
} else {
  color("SlateGray") base_shell();
  translate([0, outer_d + 10, 0]) color("SteelBlue") lid_shell();
}
