"""The compiled assistant workflow: classify the intent, gather context, answer."""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents import nodes
from app.agents.state import AssistantState


def build_assistant_graph() -> CompiledStateGraph:
    graph = StateGraph(AssistantState)
    graph.add_node("classify_intent", nodes.classify_intent)
    graph.add_node("gather_context", nodes.gather_context)
    graph.add_node("answer", nodes.answer)
    graph.add_edge(START, "classify_intent")
    graph.add_edge("classify_intent", "gather_context")
    graph.add_edge("gather_context", "answer")
    graph.add_edge("answer", END)
    return graph.compile()


ASSISTANT_GRAPH = build_assistant_graph()
