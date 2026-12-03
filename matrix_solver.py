import numpy as np
class CircuitSolver:

    def __init__(self, compiled_data):
        self.components = compiled_data["components"]
        self.nodes = compiled_data["nodes"]

        self.ground = "N0_GND"

    def solve(self):
        all_nodes = set(self.nodes.keys())
        if self.ground not in all_nodes:
            raise ValueError("Ground reference is missing!")

        unknown_nodes = sorted(all_nodes - {self.ground})
        node_index = {
            node: i for i, node in enumerate(unknown_nodes)
        }
        # Identify circuit components
        resistors = [
            c for c in self.components if c["type"] == "R"
        ]
        voltage_sources = [
            c for c in self.components if c["type"] == "V"
        ]
        unsupported = [
            c for c in self.components
            if c["type"] not in ("R", "V")
        ]
        if unsupported:
            raise NotImplementedError(
                "Capacitors and inductors require an AC "
                "or transient analysis model."
            )
        n = len(unknown_nodes)
        m = len(voltage_sources)
        if n == 0:
            raise ValueError("No unknown circuit nodes found!")

        # Create MNA matrices
        A = np.zeros((n + m, n + m))
        B = np.zeros(n + m)
        # Stamp resistor equations
        for r in resistors:
            resistance = float(r["value"])
            if resistance <= 0:
                raise ValueError("Resistance must be positive.")
            g = 1.0 / resistance
            n1 = r["node1"]
            n2 = r["node2"]
            if n1 != self.ground:
                i = node_index[n1]
                A[i, i] += g
            if n2 != self.ground:
                j = node_index[n2]
                A[j, j] += g
            if n1 != self.ground and n2 != self.ground:
                i = node_index[n1]
                j = node_index[n2]
                A[i, j] -= g
                A[j, i] -= g
        # Stamp voltage source equations
        for k, source in enumerate(voltage_sources):
            row = n + k
            p = source["node1"]
            q = source["node2"]
            if p != self.ground:
                i = node_index[p]
                A[i, row] = 1
                A[row, i] = 1
            if q != self.ground:
                j = node_index[q]
                A[j, row] = -1
                A[row, j] = -1
            B[row] = float(source["value"])
        # Solve matrix equations AX = B
        try:
            X = np.linalg.solve(A, B)
        except np.linalg.LinAlgError:
            raise ValueError(
                "Circuit equations cannot be solved. "
                "Check circuit connections."
            )
        # Extract node voltages
        voltages = {
            self.ground: 0.0
        }
        for node, i in node_index.items():
            voltages[node] = X[i]
        # Calculate resistor currents
        currents = {}
        for r in resistors:
            v1 = voltages[r["node1"]]
            v2 = voltages[r["node2"]]
            current = (v1 - v2) / float(r["value"])
            currents[r["name"]] = current
        # Extract voltage source currents
        source_currents = {}
        for k, source in enumerate(voltage_sources):
            source_currents[source["name"]] = X[n + k]
        return {
            "node_voltages": voltages,
            "resistor_currents": currents,
            "voltage_source_currents": source_currents
        }
# Example integration
if __name__ == "__main__":
    from topology_compiler import CircuitAnalyser
    sample_layout = {
        "components": [
            {"name": "V1", "type": "V", "value": 12.0, "pin1_hole": "C:2", "pin1_strip": "STRIP_TOP_1", "pin2_hole": "C:6", "pin2_strip": "STRIP_TOP_5"},
            {"name": "R1", "type": "R", "value": 1000.0, "pin1_hole": "D:2", "pin1_strip": "STRIP_TOP_1", "pin2_hole": "D:10", "pin2_strip": "STRIP_TOP_9"},
            {"name": "R2", "type": "R", "value": 2000.0, "pin1_hole": "E:10", "pin1_strip": "STRIP_TOP_9", "pin2_hole": "E:6", "pin2_strip": "STRIP_TOP_5"},
            {"name": "GND1", "type": "GND", "value": 0.0, "pin1_hole": "A:6", "pin1_strip": "STRIP_TOP_5", "pin2_hole": "A:6", "pin2_strip": "STRIP_TOP_5"}
        ],
        "jumper_wires": []
    }

    analyser = CircuitAnalyser(sample_layout)
    compiled = analyser.analyse(show_plot=False)
    solver = CircuitSolver(compiled)
    results = solver.solve()

    print("Node Voltages:", results["node_voltages"])
    print("Branch Currents:", results["resistor_currents"])
    print("Voltage Source Currents:", results["voltage_source_currents"])

