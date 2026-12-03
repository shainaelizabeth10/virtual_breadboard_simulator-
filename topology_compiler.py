import networkx as nx
import matplotlib.pyplot as plt
class CircuitAnalyser:
    def __init__(self, raw_layout: dict):
        self.raw_components = raw_layout.get("components", [])
        self.jumper_wires = raw_layout.get("jumper_wires", [])
        self.graph = nx.MultiGraph()
        self.nodes = {}
        self.resolved_components = []

    def find(self, parent: dict, strip_id: str) -> str:
        parent.setdefault(strip_id, strip_id)
        if parent[strip_id] != strip_id:
            parent[strip_id] = self.find(parent, parent[strip_id])
        return parent[strip_id]

    def union(self, parent: dict, s1: str, s2: str):
        root1 = self.find(parent, s1)
        root2 = self.find(parent, s2)
        if root1 != root2:
            parent[root2] = root1

    def analyse(self, show_plot: bool = True) -> dict:
        parent = {}
        ground_strips = set()

        # 1. Register all breadboard strips touched by components and jumper wires
        for comp in self.raw_components:
            self.find(parent, comp["pin1_strip"])
            self.find(parent, comp["pin2_strip"])
            if comp["type"] == "GND":
                ground_strips.add(comp["pin1_strip"])

        for wire in self.jumper_wires:
            self.union(parent, wire["from_strip"], wire["to_strip"])

        # 2. Assign Node Names (N0_GND for Ground reference, N1, N2... for others)
        gnd_roots = {self.find(parent, s) for s in ground_strips}
        node_names = {}
        node_counter = 1

        for strip_id in list(parent.keys()):
            root = self.find(parent, strip_id)
            if root not in node_names:
                if root in gnd_roots:
                    node_names[root] = "N0_GND"
                else:
                    node_names[root] = f"N{node_counter}"
                    node_counter += 1

        for node_name in set(node_names.values()):
            self.nodes[node_name] = []
            self.graph.add_node(node_name)

        # 3. Map non-GND components to resolved electrical nodes & build MultiGraph
        for comp in self.raw_components:
            if comp["type"] == "GND":
                continue

            n1 = node_names[self.find(parent, comp["pin1_strip"])]
            n2 = node_names[self.find(parent, comp["pin2_strip"])]

            self.nodes[n1].append(comp["name"])
            if n2 != n1:
                self.nodes[n2].append(comp["name"])

            entry = {
                "name": comp["name"],
                "type": comp["type"],
                "value": float(comp["value"]),
                "node1": n1,
                "node2": n2,
                "pin1_hole": comp.get("pin1_hole", ""),
                "pin2_hole": comp.get("pin2_hole", "")
            }
            self.resolved_components.append(entry)

            self.graph.add_edge(
                n1, n2,
                component=comp["name"],
                type=comp["type"],
                value=float(comp["value"])
            )

        # 4. Configuration Analysis (for Module 3 & Module 4)
        types_present = {c["type"] for c in self.resolved_components}
        domain = "AC_REACTIVE" if ("C" in types_present or "L" in types_present) else "DC_RESISTIVE"
        is_planar, _ = nx.check_planarity(self.graph)

        config = {
            "domain": domain,
            "num_nodes": self.graph.number_of_nodes(),
            "num_branches": self.graph.number_of_edges(),
            "has_ground": "N0_GND" in self.graph.nodes,
            "is_planar": is_planar
        }

        if show_plot and self.graph.number_of_nodes() > 0:
            self.display_graph()

        return {
            "graph": self.graph,
            "components": self.resolved_components,
            "nodes": self.nodes,
            "config": config
        }

    def display_graph(self):
        pos = nx.spring_layout(self.graph, seed=42)
        node_colors = ["#FFD43B" if n == "N0_GND" else "#A5D8FF" for n in self.graph.nodes]

        nx.draw(
            self.graph, pos,
            with_labels=True,
            node_color=node_colors,
            node_size=1800,
            font_weight="bold"
        )

        # Safely group parallel component names between the same two nodes
        edge_labels = {}
        for u, v, data in self.graph.edges(data=True):
            edge_labels.setdefault((u, v), []).append(f"{data['component']} ({data['value']:g})")

        formatted_labels = {pair: ", ".join(items) for pair, items in edge_labels.items()}
        nx.draw_networkx_edge_labels(self.graph, pos, edge_labels=formatted_labels)

        plt.title("Compiled Circuit Topology")
        plt.show()


# Standalone Test using Module 1's exact output format
if __name__ == "__main__":
    sample_breadboard_layout = {
        "components": [
            {"name": "V1", "type": "V", "value": 12.0, "pin1_hole": "C:2", "pin1_strip": "STRIP_TOP_1", "pin2_hole": "C:6", "pin2_strip": "STRIP_TOP_5"},
            {"name": "R1", "type": "R", "value": 1000.0, "pin1_hole": "D:2", "pin1_strip": "STRIP_TOP_1", "pin2_hole": "D:10", "pin2_strip": "STRIP_TOP_9"},
            {"name": "R2", "type": "R", "value": 2000.0, "pin1_hole": "E:10", "pin1_strip": "STRIP_TOP_9", "pin2_hole": "E:6", "pin2_strip": "STRIP_TOP_5"},
            {"name": "GND1", "type": "GND", "value": 0.0, "pin1_hole": "A:6", "pin1_strip": "STRIP_TOP_5", "pin2_hole": "A:6", "pin2_strip": "STRIP_TOP_5"}
        ],
        "jumper_wires": []
    }

    analyser = CircuitAnalyser(sample_breadboard_layout)
    compiled = analyser.analyse(show_plot=True)
    print("Circuit Configuration:", compiled["config"])
    print("Resolved Components:", compiled["components"])


