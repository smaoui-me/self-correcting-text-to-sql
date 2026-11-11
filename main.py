"""Interactive demo: python main.py or python main.py --question '...'"""
import argparse
import logging
import sqlite3

from src.agent.graph import build_graph
from src.agent.state import initial_state
from src.accepted_cache import AcceptedAnswerCache, database_sha256
from src.config import Settings, configure_console, create_llm, create_schema_retriever
from src.database import Database


def main() -> int:
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question")
    parser.add_argument("--accept", action="store_true",
                        help="Accept and cache a successful one-shot answer")
    parser.add_argument("--refresh", action="store_true",
                        help="Bypass an accepted cached answer and run the workflow again")
    parser.add_argument("--no-cache", action="store_true",
                        help="Disable cache reads and acceptance for this process")
    args = parser.parse_args()
    if args.accept and args.question is None:
        parser.error("--accept requires --question; use the 'accept' command interactively")
    if args.accept and args.no_cache:
        parser.error("--accept cannot be combined with --no-cache")
    logging.basicConfig(level=logging.WARNING)
    try:
        settings = Settings.load()
        database = Database(settings.database_path)
        cache = None
        if settings.cache_enabled and not args.no_cache:
            cache = AcceptedAnswerCache(settings.cache_path, database_sha256(database.path))
        if args.accept and cache is None:
            raise ValueError("Caching is disabled; enable CACHE_ENABLED to use --accept")
        # Lazily create provider-backed components only after a cache miss.
        graph = None
        retriever = None
        pending_acceptance = None
        while True:
            question = args.question if args.question is not None else input("\nAsk about Chinook (quit to exit): ")
            if question.strip().lower() in {"quit", "exit"}:
                return 0
            if args.question is None and question.strip().casefold() == "accept":
                if cache is None:
                    print("[cache_disabled] Caching is disabled.")
                elif pending_acceptance is None:
                    print("[cache_not_saved] There is no successful live answer to accept.")
                else:
                    accepted_question, accepted_state = pending_acceptance
                    entry = cache.accept(accepted_question, accepted_state, settings.model)
                    print(f"[cache_saved] Accepted at {entry['accepted_at']}.")
                    pending_acceptance = None
                continue
            if not question.strip():
                if args.question is not None:
                    raise ValueError("Question must not be empty")
                continue
            if cache is not None and not args.refresh:
                cached = cache.get(question)
                if cached is not None:
                    print(f"[cache_hit] Accepted at {cached['accepted_at']}; model={cached['model']}")
                    print(cached["generated_sql"])
                    print(cached["final_answer"])
                    pending_acceptance = None
                    if args.question is not None:
                        return 0
                    continue
            if graph is None:
                graph = build_graph(database, create_llm(settings))
                retriever = create_schema_retriever(settings, database)
            selection = retriever.select(question)
            print(f"[retrieve_schema] strategy={selection.strategy}; "
                  f"tables={', '.join(selection.selected_tables)}")
            state = initial_state(question, selection.schema)
            for event in graph.stream(state,
                                      config={"recursion_limit": 20}, stream_mode="updates"):
                for node, update in event.items():
                    print(f"[{node}]")
                    # Nodes that write no state can stream a None update.
                    # Keep consuming events so graceful_failure still runs.
                    if update is None:
                        continue
                    state.update(update)
                    if "generated_sql" in update:
                        print(update["generated_sql"])
                    if update.get("error_message"):
                        print(update["error_message"].strip().splitlines()[-1])
                    if update.get("final_answer"):
                        print(update["final_answer"])
            successful = state["execution_result"] is not None and not state["llm_error"]
            pending_acceptance = (question, state) if successful else None
            if args.accept:
                if not successful:
                    raise ValueError("Only a successfully executed answer can be accepted")
                entry = cache.accept(question, state, settings.model)
                print(f"[cache_saved] Accepted at {entry['accepted_at']}.")
            elif args.question is None and successful and cache is not None:
                print("Type 'accept' to cache this answer for future identical questions.")
            if args.question is not None:
                return 0
    except (KeyboardInterrupt, EOFError):
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Setup error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
