"""Deterministic, API-free demonstration of the LangGraph repair cycle."""
from langchain_core.messages import AIMessage

from src.agent.graph import build_graph
from src.agent.state import initial_state
from src.config import Settings, configure_console
from src.database import Database


class ScriptedModel:
    """Returns a known invalid query, its repair, and a formatted response."""

    def __init__(self):
        self.replies = iter([
            "SELECT ROUND(SUM(TotalSpnt), 2) AS Revenue FROM Invoice",
            "SELECT ROUND(SUM(Total), 2) AS Revenue FROM Invoice",
            "Total invoice revenue is $2,328.60.",
        ])

    def invoke(self, messages):
        return AIMessage(content=next(self.replies))


def main() -> None:
    configure_console()
    settings = Settings.load()
    database = Database(settings.database_path)
    graph = build_graph(database, ScriptedModel())
    state = initial_state(
        "What is total invoice revenue, rounded to two decimal places?",
        database.schema(),
    )
    print("DETERMINISTIC REPAIR DEMO")
    print("Scripted model responses demonstrate graph routing; this is not a live model-quality test.\n")
    for event in graph.stream(state, config={"recursion_limit": 20}, stream_mode="updates"):
        for node, update in event.items():
            print(f"[{node}]")
            if update is None:
                continue
            state.update(update)
            if "generated_sql" in update:
                print(update["generated_sql"])
            if update.get("error_message"):
                print(update["error_message"].strip().splitlines()[-1])
            if "execution_result" in update and not update.get("error_message"):
                print(f"Rows: {update['execution_result']}")
            if update.get("final_answer"):
                print(update["final_answer"])
    print(f"\nFailed executions: {state['retry_count']}")
    print(f"Successful final SQL: {state['generated_sql']}")


if __name__ == "__main__":
    main()
