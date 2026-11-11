from src.accepted_cache import AcceptedAnswerCache, database_sha256, normalize_question
from src.agent.state import initial_state


def successful_state(database):
    state = initial_state("Return one", database.schema())
    state.update(
        generated_sql="SELECT 1",
        execution_result={"columns": ["1"], "rows": [[1]]},
        final_answer="The answer is 1.",
    )
    return state


def test_accept_and_reuse_normalized_question(tmp_path, database):
    cache = AcceptedAnswerCache(tmp_path / "accepted.sqlite3", database_sha256(database.path))
    cache.accept("  Return   one  ", successful_state(database), "test-model")
    entry = cache.get("Return one")
    assert entry["generated_sql"] == "SELECT 1"
    assert entry["execution_result"]["rows"] == [[1]]
    assert entry["model"] == "test-model"
    assert normalize_question("Ｒｅｔｕｒｎ  One") == "Return One"
    assert cache.get("return one") is None


def test_database_hash_prevents_cross_database_hits(tmp_path, database):
    path = tmp_path / "accepted.sqlite3"
    first = AcceptedAnswerCache(path, database_sha256(database.path))
    first.accept("Return one", successful_state(database), "model")
    assert AcceptedAnswerCache(path, "different-database-hash").get("Return one") is None


def test_failed_answer_cannot_be_accepted(tmp_path, database):
    cache = AcceptedAnswerCache(tmp_path / "accepted.sqlite3", database_sha256(database.path))
    state = initial_state("Broken", database.schema())
    state["llm_error"] = "RateLimitError"
    import pytest
    with pytest.raises(ValueError, match="successfully executed"):
        cache.accept("Broken", state, "model")
