from typing import TypedDict


class ReviewState(TypedDict, total=False):
    """
    The shared state that flows through the LangGraph review graph for ONE file.

    Each agent node writes only its own key, so the four agents can run in
    parallel without overwriting each other. The merge node reads all four
    and writes `review`.
    """

    # inputs
    filename: str
    patch: str

    # written by the parallel agent nodes
    static: dict
    security: dict
    style: dict
    architecture: dict

    # written by the merge node
    review: dict
