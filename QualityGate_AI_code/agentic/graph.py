"""Builds the LangGraph assessment graph with a SQLite checkpoint; starts and resumes runs."""
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

import config
from agentic.nodes import build_nodes, route_after_load
from agentic.state import AssessmentState


def open_checkpointer(checkpoint_path):
    path = Path(checkpoint_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(str(path), check_same_thread=False))


def build_assessment_graph(dependencies, checkpointer):
    nodes = build_nodes(dependencies)
    builder = StateGraph(AssessmentState)
    for name in config.GRAPH_NODES:
        builder.add_node(name, nodes[name])
    builder.add_edge(START, "load_ncr")
    builder.add_conditional_edges("load_ncr", route_after_load,
                                  {"continue": "check_conformance", "end": END})
    order = list(config.GRAPH_NODES)
    start = order.index("check_conformance")
    for current, following in zip(order[start:], order[start + 1:]):
        builder.add_edge(current, following)
    builder.add_edge("record_outcome", END)
    return builder.compile(checkpointer=checkpointer)


def _config(assessment_id):
    return {"configurable": {"thread_id": assessment_id}}


def start_assessment(graph, assessment_id, ncr_id, opened_by):
    run_config = _config(assessment_id)
    graph.invoke({"assessment_id": assessment_id, "ncr_id": ncr_id, "opened_by": opened_by,
                  "llm_calls": []}, run_config)
    return dict(graph.get_state(run_config).values)


def resume_assessment(graph, assessment_id, decision):
    run_config = _config(assessment_id)
    graph.invoke(Command(resume=decision), run_config)
    return dict(graph.get_state(run_config).values)


def waiting_for_decision(graph, assessment_id):
    snapshot = graph.get_state(_config(assessment_id))
    return "await_decision" in (snapshot.next or ())
