import json
import logging
import time
from typing import Any, Dict, List, Optional, Sequence

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from utils.llm_output import preprocess_response

logger = logging.getLogger(__name__)
from langgraph.typing import InputT, OutputT, StateT
from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    JumpTo,
    ModelRequest,
    ModelResponse,
    OmitFromSchema,
    _InputAgentState,
    _OutputAgentState,
)

valid_agent_arg_list = [
    "middleware",
    "response_format",
    "state_schema",
    "context_schema",
    "checkpointer",
    "store",
    "interrupt_before",
    "interrupt_after",
    "debug",
    "name",
    "cache"
]


class BaseAgent:

    def __init__(
            self,
            model: BaseChatModel,
            system_prompt: Optional[str] = None,
            tools: Optional[list[Any]] = None,
            **kwargs
        ) -> None:
        """Initialize a base agent with JSON output and validation."""
        self._model = model
        self._system_prompt = system_prompt
        self._tools = tools
        self._agent_kwargs = {k: v for k, v in kwargs.items() if k in valid_agent_arg_list}
        self._agent = self._build_agent()
        self.exclude_think = kwargs.get("exclude_think", True)
        self.jsonalize_output = kwargs.get("jsonalize_output", True)

    def _build_agent(self):
        return create_agent(
            model=self._model,
            tools=self._tools,
            system_prompt=self._system_prompt,
            **self._agent_kwargs,
        )

    def set_prompts(self, system_prompt: Optional[str] = None, task_prompt: Optional[str] = None) -> None:
        """Set or update system/task prompts and rebuild the internal agent if needed."""
        if system_prompt is not None:
            self._system_prompt = system_prompt
        if task_prompt is not None:
            self._task_prompt = task_prompt
        self._agent = self._build_agent()

    def _build_prompt(self, variables: Dict[str, Any], task_prompt: Optional[str] = None) -> _InputAgentState:
        """Build chat messages for model call."""
        assert task_prompt is not None, "Either self._task_prompt or task_prompt must be provided."
        task_prompt = task_prompt
        formatted_task = task_prompt.format(**variables)  # type: ignore[union-attr]
        prompt = {
            "messages": [
                {"role": "user", "content": formatted_task}
            ]
        }
        return prompt

    def _build_messages(self, variables: Dict[str, Any], task_prompt: Optional[str] = None) -> List:
        """Build LangChain message list for direct model invocation.

        Unlike _build_prompt() which returns _InputAgentState for create_agent(),
        this returns [SystemMessage, HumanMessage] for model.invoke() / model.with_structured_output().
        """
        assert task_prompt is not None, "task_prompt must be provided."
        messages = []
        if self._system_prompt:
            messages.append(SystemMessage(content=self._system_prompt))
        formatted_task = task_prompt.format(**variables)
        messages.append(HumanMessage(content=formatted_task))
        return messages

    def invoke(self, input_dict: dict, task_prompt: Optional[str] = None) -> Any:
        """Invoke the agent with the given input text."""
        agent_name = self.__class__.__name__
        logger.info("AGENT    %s.invoke starting", agent_name)
        start = time.time()
        try:
            input_prompt = self._build_prompt(input_dict, task_prompt=task_prompt)
            for attempt in range(3):  # 1 try + 2 retries on bad JSON
                raw_output = self._agent.invoke(input_prompt)
                try:
                    output = preprocess_response(
                        raw_output, only_text=True, exclude_think=self.exclude_think, json_output=self.jsonalize_output
                    )
                    break
                except json.JSONDecodeError:
                    if not self.jsonalize_output or attempt == 2:
                        raise
                    logger.warning("AGENT    %s.invoke bad JSON, retry %d of 2", agent_name, attempt + 1)
            duration = time.time() - start
            logger.info("AGENT    %s.invoke completed (%.1fs)", agent_name, duration)
            return output
        except Exception as e:
            duration = time.time() - start
            logger.error("AGENT    %s.invoke failed (%.1fs): %s", agent_name, duration, e)
            raise
