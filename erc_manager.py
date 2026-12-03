import networkx as nx
import sympy as sp
class CircuitValidator:
    def __init__(self, compiled_data: dict):
        self.graph = compiled_data["graph"]
        self.components = compiled_data["components"]
        self.nodes = compiled_data["nodes"]
        self.config = compiled_data["config"]

        self.errors = []
        self.warnings = []
        self.audit_metrics = {}
    # 1. Validate Component Integrity & Numerical Conditioning
    def validate_components(self):
        print("\n--- [ERC 1/5] COMPONENT & PARAMETER VALIDATION ---")
        valid_types = {"R", "C", "L", "V", "I"}
        seen_names = set()
        resistor_values = []

        if not self.components:
            self.errors.append("Empty Circuit: No active components placed on the breadboard.")
            return

        for comp in self.components:
            name = comp.get("name", "Unnamed")
            ctype = comp.get("type")
            val = comp.get("value")

            if name in seen_names:
                self.errors.append(f"Duplicate Component Identifier: '{name}' appears multiple times.")
            seen_names.add(name)

            if ctype not in valid_types:
                self.errors.append(f"Unsupported Device Type '{ctype}' on {name}.")

            try:
                num_val = float(val)
                if ctype in ("R", "C", "L") and num_val <= 0:
                    self.errors.append(f"Physical Violation: {name} ({ctype}) must be > 0 (got {num_val}).")
                if ctype == "R" and num_val > 0:
                    resistor_values.append(num_val)
            except (TypeError, ValueError):
                self.errors.append(f"Non-numeric Value on {name}: '{val}'.")

        # Warn if extreme resistance ratios (> 1e12) risk floating-point ill-conditioning
        if len(resistor_values) >= 2:
            ratio = max(resistor_values) / min(resistor_values)
            if ratio > 1e12:
                self.warnings.append(
                    f"Numerical Conditioning Warning: Resistance ratio ({ratio:.2e}) exceeds 10^12; "
                    f"matrix inversion may lose precision."
                )
    # 2. Validate Reference Ground & Breadboard Short Circuits
    def validate_ground_and_shorts(self):
        print("--- [ERC 2/5] GROUND REFERENCE & SHORT-CIRCUIT CHECK ---")
        if not self.config.get("has_ground", False) or "N0_GND" not in self.graph.nodes:
            self.errors.append("Missing Reference Ground (N0_GND): Place a 'Ground Pin' on the breadboard.")
        elif self.graph.degree("N0_GND") == 0:
            self.errors.append("Unconnected Ground: 'Ground Pin' is placed on an isolated strip with no components.")

        for comp in self.components:
            n1, n2 = comp["node1"], comp["node2"]
            if n1 == n2:
                self.errors.append(
                    f"Breadboard Short Circuit: {comp['name']} has both leads ({comp.get('pin1_hole')} & "
                    f"{comp.get('pin2_hole')}) inserted into the same equipotential strip ({n1})."
                )
    # 3. Validate Kirchhoff Loop (KVL) & Cut-Set (KCL) Rules
    def validate_kirchhoff_constraints(self):
        print("--- [ERC 3/5] KIRCHHOFF LOOP (KVL) & CUT-SET (KCL) AUDIT ---")

        # Rule 3A: Ideal Voltage Source Loops (2 in parallel OR 3+ in a closed loop)
        v_graph = nx.MultiGraph()
        for comp in self.components:
            if comp["type"] == "V":
                v_graph.add_edge(comp["node1"], comp["node2"], name=comp["name"], value=comp["value"])

        if v_graph.number_of_edges() > 0:
            v_components = nx.number_connected_components(v_graph)
            if v_graph.number_of_edges() > (v_graph.number_of_nodes() - v_components):
                self.errors.append(
                    "KVL Topology Violation: Ideal voltage sources form a closed loop (or are wired in parallel) "
                    "without series resistance."
                )

        # Rule 3B: Ideal Current Source Cut-Sets (nodes fed exclusively by current sources)
        non_i_graph = nx.MultiGraph()
        non_i_graph.add_nodes_from(self.graph.nodes)
        for comp in self.components:
            if comp["type"] != "I":
                non_i_graph.add_edge(comp["node1"], comp["node2"], name=comp["name"])

        i_nodes = {c["node1"] for c in self.components if c["type"] == "I"} | {
            c["node2"] for c in self.components if c["type"] == "I"
        }
        for node in i_nodes:
            if node != "N0_GND" and non_i_graph.degree(node) == 0:
                self.errors.append(
                    f"KCL Topology Violation: Node {node} is connected exclusively to ideal current source(s), "
                    f"violating current conservation."
                )
    # 4. Validate Connectivity & Floating Pins
    def validate_connectivity(self):
        print("--- [ERC 4/5] GRAPH CONNECTIVITY & FLOATING PIN AUDIT ---")
        for node in self.graph.nodes:
            deg = self.graph.degree(node)
            if deg == 0:
                self.warnings.append(f"Isolated Node ({node}): No active component leads attached.")
            elif deg == 1:
                attached = self.nodes.get(node, [])
                self.warnings.append(
                    f"Floating Pin / Open Branch at {node}: Component(s) {attached} have a dead-end connection."
                )

        if self.graph.number_of_nodes() > 1 and not nx.is_connected(self.graph):
            num_islands = nx.number_connected_components(self.graph)
            self.warnings.append(
                f"Disconnected Sub-Circuits: Breadboard contains {num_islands} electrically isolated islands."
            )

    # 5. Symbolic MNA Matrix Rank & Consistency Audit (SymPy)
    def validate_symbolic_solvability(self):
        print("--- [ERC 5/5] SYMBOLIC MNA MATRIX RANK AUDIT (SYMPY) ---")
        if self.errors:
            print("Skipping symbolic rank check due to upstream topology errors.")
            return

        # Filter to resistive/DC steady-state branches for symbolic rank verification
        unknown_nodes = sorted(set(self.graph.nodes) - {"N0_GND"})
        v_sources = [c for c in self.components if c["type"] in ("V", "L")]
        resistors = [c for c in self.components if c["type"] == "R"]
        i_sources = [c for c in self.components if c["type"] == "I"]

        n = len(unknown_nodes)
        m = len(v_sources)
        if n == 0:
            self.errors.append("No non-ground nodes available to solve.")
            return

        node_idx = {node: idx for idx, node in enumerate(unknown_nodes)}
        A = sp.zeros(n + m, n + m)
        B = sp.zeros(n + m, 1)

        # Symbolic conductance stamps
        for r in resistors:
            g = sp.Rational(1) / sp.nsimplify(r["value"])
            n1, n2 = r["node1"], r["node2"]
            if n1 != "N0_GND":
                A[node_idx[n1], node_idx[n1]] += g
            if n2 != "N0_GND":
                A[node_idx[n2], node_idx[n2]] += g
            if n1 != "N0_GND" and n2 != "N0_GND":
                A[node_idx[n1], node_idx[n2]] -= g
                A[node_idx[n2], node_idx[n1]] -= g

        # Symbolic voltage-source / DC-inductor stamps
        for k, src in enumerate(v_sources):
            row = n + k
            p, q = src["node1"], src["node2"]
            val = sp.nsimplify(src["value"]) if src["type"] == "V" else sp.Integer(0)
            if p != "N0_GND":
                A[node_idx[p], row] = 1
                A[row, node_idx[p]] = 1
            if q != "N0_GND":
                A[node_idx[q], row] = -1
                A[row, node_idx[q]] = -1
            B[row, 0] = val

        # Symbolic current-source stamps
        for isrc in i_sources:
            val = sp.nsimplify(isrc["value"])
            p, q = isrc["node1"], isrc["node2"]
            if p != "N0_GND":
                B[node_idx[p], 0] -= val
            if q != "N0_GND":
                B[node_idx[q], 0] += val

        rank_A = A.rank()
        augmented = A.row_join(B)
        rank_aug = augmented.rank()
        total_unknowns = n + m

        self.audit_metrics = {
            "matrix_dimension": f"{total_unknowns}x{total_unknowns}",
            "rank_A": int(rank_A),
            "rank_augmented": int(rank_aug),
            "nullity": int(total_unknowns - rank_A)
        }

        if rank_A != rank_aug:
            self.errors.append(
                f"Symbolic Matrix Inconsistency: rank(A)={rank_A} != rank([A|B])={rank_aug}. "
                f"Circuit equations contradict each other."
            )
        elif rank_A < total_unknowns:
            self.errors.append(
                f"Singular / Underdetermined System: rank(A)={rank_A} < {total_unknowns} unknowns. "
                f"Check for floating sub-circuits or series capacitors blocking DC path to Ground."
            )
        else:
            print(f"Symbolic Rank Verified: Full rank ({rank_A}/{total_unknowns}). Unique solution guaranteed.")

    # 6. Execute Complete Validation Suite
    def run_validation(self) -> dict:
        print("\n================ MODULE 3: ERC AUDIT ================")
        self.validate_components()
        self.validate_ground_and_shorts()
        self.validate_kirchhoff_constraints()
        self.validate_connectivity()
        self.validate_symbolic_solvability()

        is_valid = len(self.errors) == 0
        print("\n================ VALIDATION SUMMARY =================")
        if is_valid:
            print("STATUS: PASSED (Ready for Module 4 Matrix Solver)")
        else:
            print(f"STATUS: FAILED ({len(self.errors)} Error(s), {len(self.warnings)} Warning(s))")
            for err in self.errors:
                print("  [ERROR]", err)
        for warn in self.warnings:
            print("  [WARNING]", warn)

        return {
            "is_valid": is_valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "matrix_audit": self.audit_metrics
        }
