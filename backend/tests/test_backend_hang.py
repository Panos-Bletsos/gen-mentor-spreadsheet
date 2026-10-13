"""One hung LLM call must not freeze the backend (B-P904-1). No network calls.

Run with: .venv/bin/python -m pytest --noconftest tests/test_backend_hang.py -q
"""

import ast
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from base.llm_factory import LLMFactory  # noqa: E402


def test_openai_client_has_timeout_and_retries():
    llm = LLMFactory.create(model="gpt-x", model_provider="openai", api_key="sk-test", reasoning_effort="low")
    assert llm.request_timeout == 90
    assert llm.max_retries == 2

    llm = LLMFactory.create(model="gpt-x", model_provider="openai", api_key="sk-test", timeout=5)
    assert llm.request_timeout == 5


FAST_ASYNC_OK = {"configure_provider"}  # only writes backend/.env, no LLM call


def test_post_endpoints_without_await_are_sync():
    # An async endpoint that calls blocking LLM code runs on the event loop and blocks every other request.
    with open(os.path.join(BACKEND_DIR, "main.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    blocking = []
    for node in tree.body:
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        is_post = any(
            isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "post"
            for d in node.decorator_list
        )
        if node.name in FAST_ASYNC_OK:
            continue
        if is_post and not any(isinstance(n, ast.Await) for n in ast.walk(node)):
            blocking.append(node.name)
    assert blocking == []
