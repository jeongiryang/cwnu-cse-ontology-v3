"""Request-scoped query provenance. Only executed statements and bounded parameters."""
from contextvars import ContextVar

queries = ContextVar("curriculum_executed_queries",default=None)


def run(executor, statement, **parameters):
    log = queries.get()
    entry = {"cypher":statement.strip(),"parameters":parameters}
    if log is not None:
        log.append(entry)
    try:
        return executor.run(statement,**parameters)
    except Exception as error:
        entry["error_type"] = type(error).__name__
        raise
