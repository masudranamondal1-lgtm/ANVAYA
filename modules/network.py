"""Entity networks for a scope of documents.

Two kinds:
- "relationships": the relationships the researcher recorded (directed, typed).
- "together": entities mentioned in the same passage (undirected, weighted by the number of passages).
"""
from __future__ import annotations

import io
import math

import networkx as nx
import pandas as pd

MODES = ("together", "relationships")


def _ph(ids) -> str:
    return ", ".join("?" for _ in ids) or "''"


def entity_nodes(conn, doc_ids: list[str]) -> dict[str, dict]:
    """Every active entity mentioned in the scope, with its mention count."""
    rows = conn.execute(f"""
        SELECT e.entity_id, e.canonical_name, c.name AS category_name, COUNT(m.mention_id) AS mentions,
               COUNT(DISTINCT m.doc_id) AS documents
        FROM mentions m JOIN entities e ON e.entity_id = m.entity_id AND e.deleted_at IS NULL
        LEFT JOIN entity_categories c ON c.category_id = e.category_id
        WHERE m.deleted_at IS NULL AND m.doc_id IN ({_ph(doc_ids)})
        GROUP BY e.entity_id""", list(doc_ids)).fetchall()
    return {r["entity_id"]: dict(r) for r in rows}


def together_edges(conn, doc_ids: list[str]) -> list[dict]:
    """Pairs of entities mentioned in the same passage; weight = number of passages they share."""
    rows = conn.execute(f"""
        SELECT a.entity_id AS source, b.entity_id AS target, COUNT(DISTINCT a.passage_id) AS weight
        FROM (SELECT DISTINCT entity_id, passage_id FROM mentions WHERE deleted_at IS NULL AND doc_id IN ({_ph(doc_ids)})) a
        JOIN (SELECT DISTINCT entity_id, passage_id FROM mentions WHERE deleted_at IS NULL AND doc_id IN ({_ph(doc_ids)})) b
             ON a.passage_id = b.passage_id AND a.entity_id < b.entity_id
        JOIN entities ea ON ea.entity_id = a.entity_id AND ea.deleted_at IS NULL
        JOIN entities eb ON eb.entity_id = b.entity_id AND eb.deleted_at IS NULL
        GROUP BY a.entity_id, b.entity_id""", list(doc_ids) * 2).fetchall()
    return [{"source": r["source"], "target": r["target"], "weight": r["weight"], "type": "mentioned together"} for r in rows]


def relationship_edges(conn, doc_ids: list[str]) -> list[dict]:
    rows = conn.execute(f"""
        SELECT r.relationship_id, r.source_entity_id AS source, r.target_entity_id AS target, rt.name AS type,
               rt.directed, r.description, r.doc_id
        FROM relationships r JOIN relationship_types rt ON rt.type_id = r.type_id
        JOIN entities s ON s.entity_id = r.source_entity_id AND s.deleted_at IS NULL
        JOIN entities t ON t.entity_id = r.target_entity_id AND t.deleted_at IS NULL
        WHERE r.deleted_at IS NULL AND (r.doc_id IN ({_ph(doc_ids)}) OR r.doc_id IS NULL)
        ORDER BY r.created_at""", list(doc_ids)).fetchall()
    return [{**dict(r), "weight": 1, "directed": bool(r["directed"])} for r in rows]


def build(conn, doc_ids: list[str], mode: str = "together") -> tuple[dict, list]:
    """(nodes, edges) for the scope. Relationship endpoints not mentioned in the scope are still nodes."""
    if mode not in MODES:
        raise ValueError(mode)
    nodes = entity_nodes(conn, doc_ids)
    if mode == "together":
        return nodes, together_edges(conn, doc_ids)
    edges = relationship_edges(conn, doc_ids)
    missing = {e[k] for e in edges for k in ("source", "target")} - set(nodes)
    if missing:
        for r in conn.execute(f"""SELECT e.entity_id, e.canonical_name, c.name AS category_name FROM entities e
                                 LEFT JOIN entity_categories c ON c.category_id = e.category_id
                                 WHERE e.entity_id IN ({_ph(missing)})""", list(missing)):
            nodes[r["entity_id"]] = {**dict(r), "mentions": 0, "documents": 0}
    return nodes, edges


def filter_graph(nodes: dict, edges: list, *, categories=None, min_weight: int = 1, limit: int | None = None,
                 focus: str | None = None, connected_only: bool = True) -> tuple[dict, list]:
    """Narrow a network for display.

    categories: keep only entities in these categories. min_weight: drop weaker links.
    focus: keep the entity and its direct neighbours. limit: keep the most connected entities.
    connected_only: drop entities with no remaining link (in relationship mode an entity is only shown if linked).
    """
    keep = {k: v for k, v in nodes.items() if not categories or v.get("category_name") in categories}
    kept_edges = [e for e in edges if e["source"] in keep and e["target"] in keep and e.get("weight", 1) >= min_weight]
    if focus:
        if focus not in keep:
            return {}, []
        near = {focus} | {e["target"] for e in kept_edges if e["source"] == focus} | {e["source"] for e in kept_edges if e["target"] == focus}
        keep = {k: v for k, v in keep.items() if k in near}
        kept_edges = [e for e in kept_edges if e["source"] in keep and e["target"] in keep]
    if connected_only:
        linked = {e[k] for e in kept_edges for k in ("source", "target")}
        if focus:
            linked.add(focus)
        keep = {k: v for k, v in keep.items() if k in linked}
    if limit and len(keep) > limit:
        strength = degree(keep, kept_edges, weighted=True)
        top = sorted(keep, key=lambda k: (-strength.get(k, 0), -keep[k].get("mentions", 0), keep[k]["canonical_name"]))[:limit]
        if focus and focus in keep and focus not in top:
            top[-1] = focus
        keep = {k: keep[k] for k in top}
        kept_edges = [e for e in kept_edges if e["source"] in keep and e["target"] in keep]
    return keep, kept_edges


def degree(nodes: dict, edges: list, weighted: bool = False) -> dict[str, int]:
    out = {k: 0 for k in nodes}
    for e in edges:
        w = e.get("weight", 1) if weighted else 1
        for k in (e["source"], e["target"]):
            if k in out:
                out[k] += w
    return out


def neighbours(entity_id: str, nodes: dict, edges: list) -> list[dict]:
    """Links of one entity, strongest first."""
    out = []
    for e in edges:
        if entity_id not in (e["source"], e["target"]):
            continue
        other = e["target"] if e["source"] == entity_id else e["source"]
        if other not in nodes:
            continue
        direction = "" if not e.get("directed") else ("→" if e["source"] == entity_id else "←")
        out.append({"entity_id": other, "name": nodes[other]["canonical_name"], "category_name": nodes[other].get("category_name"),
                    "weight": e.get("weight", 1), "type": e.get("type"), "direction": direction})
    return sorted(out, key=lambda r: (-r["weight"], r["name"]))


def node_size(mentions: int, smallest: int = 12, largest: int = 40, top: int = 1) -> float:
    if top <= 1:
        return (smallest + largest) / 2
    return smallest + (largest - smallest) * math.sqrt(max(mentions, 0)) / math.sqrt(top)


def to_networkx(nodes: dict, edges: list, mode: str):
    G = nx.MultiDiGraph() if mode == "relationships" else nx.Graph()
    for k, v in nodes.items():
        G.add_node(k, label=v["canonical_name"], category=v.get("category_name") or "", mention_count=int(v.get("mentions") or 0))
    for i, e in enumerate(edges):
        if mode == "relationships":
            G.add_edge(e["source"], e["target"], key=str(e.get("relationship_id", i)), label=e.get("type") or "",
                       directed=bool(e.get("directed")))
        else:
            G.add_edge(e["source"], e["target"], weight=int(e["weight"]), label="mentioned together")
    return G


def to_gexf(nodes: dict, edges: list, mode: str) -> bytes:
    buf = io.BytesIO()
    nx.write_gexf(to_networkx(nodes, edges, mode), buf)
    return buf.getvalue()


def to_csv(nodes: dict, edges: list) -> tuple[bytes, bytes]:
    node_rows = [{"id": k, "label": v["canonical_name"], "category": v.get("category_name") or "",
                  "mention_count": v.get("mentions") or 0} for k, v in nodes.items()]
    names = {k: v["canonical_name"] for k, v in nodes.items()}
    edge_rows = [{"source": e["source"], "target": e["target"], "source_label": names.get(e["source"], ""),
                  "target_label": names.get(e["target"], ""), "type": e.get("type") or "", "weight": e.get("weight", 1),
                  "directed": bool(e.get("directed", False))} for e in edges]
    cols_n = ["id", "label", "category", "mention_count"]
    cols_e = ["source", "target", "source_label", "target_label", "type", "weight", "directed"]
    return (pd.DataFrame(node_rows, columns=cols_n).to_csv(index=False).encode("utf-8-sig"),
            pd.DataFrame(edge_rows, columns=cols_e).to_csv(index=False).encode("utf-8-sig"))
