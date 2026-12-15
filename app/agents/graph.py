"""The compiled assistant workflow: classify the intent, gather context, answer, then propose
memories and pause for approval when there are any."""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents import memory_nodes, nodes
from app.agents.state import AssistantState


def build_assistant_graph() -> CompiledStateGraph:
    graph = StateGraph(AssistantState)
    graph.add_node("classify_intent", nodes.classify_intent)
    graph.add_node("gather_context", nodes.gather_context)
    graph.add_node("answer", nodes.answer)
    graph.add_node("extract_memory", memory_nodes.extract_memory)
    graph.add_node("request_approval", memory_nodes.request_approval)
    graph.add_edge(START, "classify_intent")
    graph.add_edge("classify_intent", "gather_context")
    graph.add_edge("gather_context", "answer")
    graph.add_edge("answer", "extract_memory")
    graph.add_conditional_edges(
        "extract_memory",
        memory_nodes.route_after_extraction,
        {"request_approval": "request_approval", "done": END},
    )
    graph.add_edge("request_approval", END)
    return graph.compile()


ASSISTANT_GRAPH = build_assistant_graph()
