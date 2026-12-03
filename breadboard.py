import sys
import json
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QGraphicsView, QGraphicsScene,
    QGraphicsItem, QToolBar, QDockWidget, QTextEdit, QInputDialog, QStatusBar
)
from PySide6.QtGui import QPainter, QPen, QColor, QFont, QAction, QKeySequence, QPainterPath
from PySide6.QtCore import Qt, QRectF, QPointF
from topology_compiler import CircuitAnalyser
from erc_manager import CircuitValidator
from matrix_solver import CircuitSolver

# 1. Breadboard Physical Dimensions
PITCH = 20        # 20 pixels between adjacent holes
NUM_COLS = 30     # 30 columns across
BOARD_X = 40      # Left margin
BOARD_Y = 50      # Top margin

ROW_DEFS = [
    ("TOP_+", BOARD_Y + 0 * PITCH),
    ("TOP_-", BOARD_Y + 1 * PITCH),
    ("A",     BOARD_Y + 3 * PITCH),
    ("B",     BOARD_Y + 4 * PITCH),
    ("C",     BOARD_Y + 5 * PITCH),
    ("D",     BOARD_Y + 6 * PITCH),
    ("E",     BOARD_Y + 7 * PITCH),
    ("F",     BOARD_Y + 9 * PITCH),
    ("G",     BOARD_Y + 10 * PITCH),
    ("H",     BOARD_Y + 11 * PITCH),
    ("I",     BOARD_Y + 12 * PITCH),
    ("J",     BOARD_Y + 13 * PITCH),
    ("BOT_+", BOARD_Y + 15 * PITCH),
    ("BOT_-", BOARD_Y + 16 * PITCH),
]

# 2. Hole Lookup Dictionary: (x, y) -> {"hole": "C:10", "strip_id": "STRIP_TOP_9"}
VALID_HOLES = {}
for col in range(NUM_COLS):
    hx = BOARD_X + col * PITCH
    for row_name, hy in ROW_DEFS:
        if row_name in ("TOP_+", "TOP_-", "BOT_+", "BOT_-"):
            strip_id = f"RAIL_{row_name}"
        elif row_name in ("A", "B", "C", "D", "E"):
            strip_id = f"STRIP_TOP_{col}"
        else:
            strip_id = f"STRIP_BOT_{col}"

        VALID_HOLES[(hx, hy)] = {
            "hole": f"{row_name}:{col + 1}",
            "strip_id": strip_id
        }


def snap_to_nearest_hole(pos: QPointF) -> QPointF:
    """Finds the closest valid breadboard pinhole (x, y) to a given scene position."""
    best_coord = (BOARD_X, BOARD_Y)
    min_dist = float("inf")
    for hx, hy in VALID_HOLES.keys():
        dist = (pos.x() - hx) ** 2 + (pos.y() - hy) ** 2
        if dist < min_dist:
            min_dist = dist
            best_coord = (hx, hy)
    return QPointF(best_coord[0], best_coord[1])
class BreadboardBackground(QGraphicsItem):
    """Draws the breadboard plastic body, power lines, ravine, and pinholes."""
    def __init__(self):
        super().__init__()
        self.setZValue(-10)
        self.width = BOARD_X * 2 + (NUM_COLS - 1) * PITCH
        self.height = BOARD_Y * 2 + 16 * PITCH

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.width, self.height)

    def paint(self, painter: QPainter, option, widget=None):
        painter.setBrush(QColor("#F8F9FA"))
        painter.setPen(QPen(QColor("#ADB5BD"), 2))
        painter.drawRoundedRect(10, 20, self.width - 20, self.height - 40, 10, 10)

        x_start, x_end = BOARD_X, BOARD_X + (NUM_COLS - 1) * PITCH
        painter.setPen(QPen(QColor("#E03131"), 2))
        painter.drawLine(x_start, BOARD_Y - 10, x_end, BOARD_Y - 10)
        painter.drawLine(x_start, BOARD_Y + 15 * PITCH - 10, x_end, BOARD_Y + 15 * PITCH - 10)

        painter.setPen(QPen(QColor("#1971C2"), 2))
        painter.drawLine(x_start, BOARD_Y + PITCH + 10, x_end, BOARD_Y + PITCH + 10)
        painter.drawLine(x_start, BOARD_Y + 16 * PITCH + 10, x_end, BOARD_Y + 16 * PITCH + 10)

        ravine_y = BOARD_Y + 8 * PITCH - 7
        painter.setBrush(QColor("#DEE2E6"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(12, ravine_y, self.width - 24, 14)

        painter.setPen(QColor("#495057"))
        painter.setFont(QFont("SansSerif", 7))
        for col in range(NUM_COLS):
            if (col + 1) % 5 == 0 or col == 0:
                hx = BOARD_X + col * PITCH
                painter.drawText(QRectF(hx - 10, BOARD_Y + 2 * PITCH - 8, 20, 14),
                                 Qt.AlignmentFlag.AlignCenter, str(col + 1))

        for row_name, hy in ROW_DEFS:
            if len(row_name) == 1:
                painter.drawText(QRectF(15, hy - 7, 16, 14), Qt.AlignmentFlag.AlignCenter, row_name)

        painter.setBrush(QColor("#343A40"))
        painter.setPen(QPen(QColor("#868E96"), 1))
        for hx, hy in VALID_HOLES.keys():
            painter.drawRect(QRectF(hx - 2.5, hy - 2.5, 5, 5))


class ComponentItem(QGraphicsItem):
    """Draggable, rotatable component enforcing valid dual-pin hole placement."""
    def __init__(self, comp_type: str, name: str, value: float):
        super().__init__()
        self.comp_type = comp_type
        self.name = name
        self.value = value
        self.last_valid_pos = QPointF(BOARD_X + 6 * PITCH, BOARD_Y + 5 * PITCH)

        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
            QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.pin1_local = QPointF(-40, 0)
        self.pin2_local = QPointF(40, 0) if comp_type != 'GND' else QPointF(-40, 0)

    def boundingRect(self) -> QRectF:
        return QRectF(-45, -35, 90, 65)

    def paint(self, painter: QPainter, option, widget=None):
        pen = QPen(QColor("#0078D7") if self.isSelected() else Qt.GlobalColor.black, 2)
        painter.setPen(pen)

        if self.comp_type == 'R':
            painter.drawLine(QPointF(-40, 0), QPointF(-20, 0))
            painter.drawLine(QPointF(20, 0), QPointF(40, 0))
            painter.setBrush(QColor("#FFE8CC"))
            painter.drawRect(QRectF(-20, -8, 40, 16))
            label = f"{self.name} ({self.value:g}Ω)"

        elif self.comp_type == 'C':
            painter.drawLine(QPointF(-40, 0), QPointF(-5, 0))
            painter.drawLine(QPointF(5, 0), QPointF(40, 0))
            painter.drawLine(QPointF(-5, -12), QPointF(-5, 12))
            painter.drawLine(QPointF(5, -12), QPointF(5, 12))
            label = f"{self.name} ({self.value:g}F)"

        elif self.comp_type == 'L':
            painter.drawLine(QPointF(-40, 0), QPointF(-18, 0))
            painter.drawLine(QPointF(18, 0), QPointF(40, 0))
            path = QPainterPath()
            path.moveTo(-18, 0)
            for x_start in (-18, -6, 6):
                path.arcTo(QRectF(x_start, -7, 12, 14), 180, -180)
            painter.drawPath(path)
            label = f"{self.name} ({self.value:g}H)"

        elif self.comp_type == 'V':
            painter.drawLine(QPointF(-40, 0), QPointF(-16, 0))
            painter.drawLine(QPointF(16, 0), QPointF(40, 0))
            painter.setBrush(QColor("#FFF3BF"))
            painter.drawEllipse(QPointF(0, 0), 16, 16)
            painter.drawText(QRectF(-16, -16, 32, 32), Qt.AlignmentFlag.AlignCenter, "+ -")
            label = f"{self.name} ({self.value:g}V)"

        elif self.comp_type == 'GND':
            painter.drawLine(QPointF(-40, 0), QPointF(-20, 0))
            painter.drawLine(QPointF(-20, -10), QPointF(-20, 10))
            painter.drawLine(QPointF(-15, -6), QPointF(-15, 6))
            painter.drawLine(QPointF(-10, -3), QPointF(-10, 3))
            label = "GND"

        painter.setBrush(QColor("#FA5252"))
        painter.drawEllipse(self.pin1_local, 3.5, 3.5)
        if self.comp_type != 'GND':
            painter.drawEllipse(self.pin2_local, 3.5, 3.5)

        painter.setFont(QFont("SansSerif", 8, QFont.Weight.Bold))
        painter.drawText(QRectF(-45, -30, 90, 18), Qt.AlignmentFlag.AlignCenter, label)

    def get_pin_coords_at(self, candidate_pos: QPointF):
        """Returns exact integer (x, y) coordinates for both pins at a candidate position."""
        offset = candidate_pos - self.pos()
        p1 = self.mapToScene(self.pin1_local) + offset
        p2 = self.mapToScene(self.pin2_local) + offset
        return (round(p1.x()), round(p1.y())), (round(p2.x()), round(p2.y()))

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            pin1_scene = value + self.mapToParent(self.pin1_local) - self.pos()
            snapped_pin1 = snap_to_nearest_hole(pin1_scene)
            candidate_pos = value + (snapped_pin1 - pin1_scene)

            c1, c2 = self.get_pin_coords_at(candidate_pos)
            if c1 not in VALID_HOLES or c2 not in VALID_HOLES:
                return self.pos()

            if self.scene() and self.scene().is_hole_occupied({c1, c2}, ignore_item=self):
                return self.pos()

            self.last_valid_pos = candidate_pos
            return candidate_pos

        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event):
        if self.comp_type != 'GND':
            new_val, ok = QInputDialog.getDouble(
                None, "Edit Value", f"Enter value for {self.name} (SI units):",
                self.value, -1e9, 1e9, 9
            )
            if ok:
                self.value = new_val
                self.update()
        super().mouseDoubleClickEvent(event)

class JumperWireItem(QGraphicsItem):
    """Insulated breadboard jumper wire connecting any two unoccupied holes."""
    def __init__(self, start_pos: QPointF, end_pos: QPointF):
        super().__init__()
        self.p1 = snap_to_nearest_hole(start_pos)
        self.p2 = snap_to_nearest_hole(end_pos)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)

    def boundingRect(self) -> QRectF:
        return QRectF(self.p1, self.p2).normalized().adjusted(-8, -8, 8, 8)

    def paint(self, painter: QPainter, option, widget=None):
        pen = QPen(QColor("#0078D7") if self.isSelected() else QColor("#2B8A3E"), 3,
                       Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(self.p1, self.p2)

        painter.setBrush(QColor("#CED4DA"))
        painter.setPen(QPen(Qt.GlobalColor.black, 1))
        painter.drawEllipse(self.p1, 3, 3)
        painter.drawEllipse(self.p2, 3, 3)

class BreadboardScene(QGraphicsScene):
    """Manages breadboard holes, occupancy checks, and jumper wire placement."""

    def __init__(self, status_callback=None):
        super().__init__(0, 0, 700, 440)
        self.addItem(BreadboardBackground())
        self.wire_mode = False
        self.wire_start = None
        self.status_callback = status_callback

    def notify(self, msg: str):
        if self.status_callback:
            self.status_callback(msg)

    def is_hole_occupied(self, target_coords: set, ignore_item=None) -> bool:
        """Checks if any component pin or jumper wire end is already inside target_coords."""
        for item in self.items():
            if item is ignore_item:
                continue
            if isinstance(item, ComponentItem):
                c1, c2 = item.get_pin_coords_at(item.pos())
                if c1 in target_coords or c2 in target_coords:
                    return True
            elif isinstance(item, JumperWireItem):
                w1 = (round(item.p1.x()), round(item.p1.y()))
                w2 = (round(item.p2.x()), round(item.p2.y()))
                if w1 in target_coords or w2 in target_coords:
                    return True
        return False

    def find_free_spawn_pos(self, item: ComponentItem) -> QPointF:
        """Finds an open horizontal slot on the breadboard when adding a new component."""
        for row_y in [BOARD_Y + 5 * PITCH, BOARD_Y + 4 * PITCH, BOARD_Y + 10 * PITCH, BOARD_Y + 11 * PITCH]:
            for col in range(2, NUM_COLS - 6, 2):
                candidate = QPointF(BOARD_X + col * PITCH, row_y)
                c1, c2 = item.get_pin_coords_at(candidate)
                if c1 in VALID_HOLES and c2 in VALID_HOLES and not self.is_hole_occupied({c1, c2}):
                    return candidate
        return QPointF(BOARD_X + 6 * PITCH, BOARD_Y + 5 * PITCH)

    def mousePressEvent(self, event):
        if self.wire_mode and event.button() == Qt.MouseButton.LeftButton:
            clicked_hole = snap_to_nearest_hole(event.scenePos())
            coord = (round(clicked_hole.x()), round(clicked_hole.y()))

            if self.is_hole_occupied({coord}):
                self.notify(f"Hole {VALID_HOLES[coord]['hole']} is already occupied!")
                return

            if self.wire_start is None:
                self.wire_start = clicked_hole
                self.notify(f"Wire started at {VALID_HOLES[coord]['hole']}. Click destination hole...")
            else:
                if self.wire_start != clicked_hole:
                    self.addItem(JumperWireItem(self.wire_start, clicked_hole))
                    self.notify("Jumper wire connected.")
                self.wire_start = None
            return
        super().mousePressEvent(event)
class BreadboardWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Virtual Breadboard")
        self.resize(1150, 620)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        self.scene = BreadboardScene(status_callback=self.status_bar.showMessage)
        self.view = QGraphicsView(self.scene)
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setCentralWidget(self.view)

        self.counts = {'R': 0, 'C': 0, 'L': 0, 'V': 0, 'GND': 0}
        self._setup_toolbar()
        self._setup_raw_dock()

    def _setup_toolbar(self):
        tb = QToolBar("Components")
        self.addToolBar(tb)

        for comp_type, label, default_val in [
            ('R', 'Resistor', 1000.0),
            ('C', 'Capacitor', 1e-6),
            ('L', 'Inductor', 1e-3),
            ('V', 'DC Supply', 5.0),
            ('GND', 'Ground Pin', 0.0)
        ]:
            act = QAction(label, self)
            act.triggered.connect(lambda checked, ct=comp_type, dv=default_val: self.add_component(ct, dv))
            tb.addAction(act)

        tb.addSeparator()

        self.wire_action = QAction("Place Jumper Wire", self)
        self.wire_action.setCheckable(True)
        self.wire_action.toggled.connect(self.toggle_wire_mode)
        tb.addAction(self.wire_action)

        rotate_act = QAction("Rotate 90° (R)", self)
        rotate_act.setShortcut(QKeySequence("R"))
        rotate_act.triggered.connect(self.rotate_selected)
        tb.addAction(rotate_act)

        del_act = QAction("Delete (Del)", self)
        del_act.setShortcut(QKeySequence.StandardKey.Delete)
        del_act.triggered.connect(self.delete_selected)
        tb.addAction(del_act)

        tb.addSeparator()

        export_act = QAction("Send Raw Layout to Module 2 ->", self)
        export_act.triggered.connect(self.export_raw_layout)
        tb.addAction(export_act)

    def _setup_raw_dock(self):
        dock = QDockWidget("Raw Physical Breadboard Layout (Input to Module 2)", self)
        self.layout_display = QTextEdit()
        self.layout_display.setReadOnly(True)
        dock.setWidget(self.layout_display)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

    def add_component(self, comp_type: str, default_val: float):
        self.wire_action.setChecked(False)
        self.counts[comp_type] += 1
        name = f"{comp_type}{self.counts[comp_type]}"
        item = ComponentItem(comp_type, name, default_val)
        spawn_pos = self.scene.find_free_spawn_pos(item)
        item.setPos(spawn_pos)
        self.scene.addItem(item)
        self.status_bar.showMessage(f"Added {name}. Drag to move, press 'R' to rotate, double-click to edit.")

    def toggle_wire_mode(self, checked: bool):
        self.scene.wire_mode = checked
        self.scene.wire_start = None
        self.view.setCursor(Qt.CursorShape.CrossCursor if checked else Qt.CursorShape.ArrowCursor)
        self.status_bar.showMessage("Wire Mode ON: Click start hole, then end hole." if checked else "Select Mode")

    def rotate_selected(self):
        for item in self.scene.selectedItems():
            if isinstance(item, ComponentItem):
                old_rot = item.rotation()
                new_rot = (old_rot + 90) % 360
                item.setRotation(new_rot)
                c1, c2 = item.get_pin_coords_at(item.pos())

                if c1 not in VALID_HOLES or c2 not in VALID_HOLES or self.scene.is_hole_occupied({c1, c2}, ignore_item=item):
                    item.setRotation(old_rot)
                    self.status_bar.showMessage("Cannot rotate here: Pin 2 would hit the ravine, edge, or an occupied hole!")
                else:
                    self.status_bar.showMessage(f"Rotated {item.name} to {int(new_rot)}°.")

    def delete_selected(self):
        for item in self.scene.selectedItems():
            self.scene.removeItem(item)
        self.status_bar.showMessage("Removed selected item(s).")

    def export_raw_layout(self):
        """Outputs pure physical hole placements for Module 2 (topology_compiler.py)."""
        components = []
        jumper_wires = []

        for item in self.scene.items():
            if isinstance(item, ComponentItem):
                c1, c2 = item.get_pin_coords_at(item.pos())
                h1, h2 = VALID_HOLES[c1], VALID_HOLES[c2]
                components.append({
                    "name": item.name,
                    "type": item.comp_type,
                    "value": item.value,
                    "pin1_hole": h1["hole"],
                    "pin1_strip": h1["strip_id"],
                    "pin2_hole": h2["hole"],
                    "pin2_strip": h2["strip_id"]
                })
            elif isinstance(item, JumperWireItem):
                c1 = (round(item.p1.x()), round(item.p1.y()))
                c2 = (round(item.p2.x()), round(item.p2.y()))
                h1, h2 = VALID_HOLES[c1], VALID_HOLES[c2]
                jumper_wires.append({
                    "from_hole": h1["hole"],
                    "from_strip": h1["strip_id"],
                    "to_hole": h2["hole"],
                    "to_strip": h2["strip_id"]
                })

        raw_layout = {"components": components, "jumper_wires": jumper_wires}
        #MODULE 2: Compile Topology and Graph
        analyser = CircuitAnalyser(raw_layout)
        compiled_data = analyser.analyse(show_plot=False)
        #MODULE 3: Run Electrical Rule Check (ERC)
        validator = CircuitValidator(compiled_data)
        erc_report = validator.run_validation()
        if not erc_report["is_valid"]:
            self.layout_display.setText(json.dumps(erc_report, indent=2))
            self.status_bar.showMessage("ERC Failed! Fix circuit errors shown on the right.")
            return None
        #MODULE 4: Solve Circuit Equations
        solver = CircuitSolver(compiled_data)
        results = solver.solve()
        try:
            solver = CircuitSolver(compiled_data)
            results = solver.solve()
        except NotImplementedError as e:
            self.layout_display.setText(json.dumps({
                "status": "FUTURE_SCOPE",
                "config": compiled_data["config"],
                "message": str(e)
            }, indent=2))
            self.status_bar.showMessage("AC/Transient solver for C & L is scoped for Future Work.")
            return None
        summary = {
            "erc_status": "PASSED",
            "warnings": erc_report["warnings"],
            "matrix_audit": erc_report["matrix_audit"],
            "config": compiled_data["config"],
            "node_voltages": results["node_voltages"],
            "resistor_currents": results["resistor_currents"],
            "voltage_source_currents": results["voltage_source_currents"]
        }
        self.layout_display.setText(json.dumps(summary, indent=2))
        self.status_bar.showMessage("Module 2 compiled circuit graph successfully!")
        return summary

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = BreadboardWindow()
    window.show()
    sys.exit(app.exec())
