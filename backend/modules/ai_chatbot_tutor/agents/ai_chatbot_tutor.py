from __future__ import annotations

import ast
import json
import logging
from typing import Any, List, Mapping, Optional, Sequence

from pydantic import BaseModel, field_validator

from base import BaseAgent
from base.search_rag import SearchRagManager, format_docs
from modules.ai_chatbot_tutor.formula_guard import guard_reply
from utils.tracing import TraceSession

logger = logging.getLogger(__name__)
from modules.ai_chatbot_tutor.prompts.ai_chatbot_tutor import (
	ai_tutor_chatbot_system_prompt,
	ai_tutor_chatbot_task_prompt,
	ai_tutor_exercise_task_prompt,
	exercise_formula_line,
	exercise_formula_rule,
	exercise_review_done_rule,
)


def _stringify_history(messages: Any) -> str:
	if messages is None or len(messages) == 0:
		return ""
	if isinstance(messages, str):
		try:
			messages = ast.literal_eval(messages)
		except Exception:
			return messages
	lines: List[str] = []
	for m in list(messages or []):
		if isinstance(m, Mapping):
			role = str(m.get("role", "user"))
			content = str(m.get("content", ""))
		else:
			role = "user"
			content = str(m)
		lines.append(f"{role}: {content}")
	return "\n".join(lines)


def _last_user_query(messages: Any) -> str:
	if messages is None:
		return ""
	if isinstance(messages, str):
		try:
			messages = ast.literal_eval(messages)
		except Exception:
			return messages
	for m in reversed(list(messages or [])):
		if isinstance(m, Mapping) and str(m.get("role", "")).lower() == "user":
			return str(m.get("content", "")).strip()
	# fallback: last content
	if messages:
		last = messages[-1]
		if isinstance(last, Mapping):
			return str(last.get("content", "")).strip()
		return str(last).strip()
	return ""


class TutorChatPayload(BaseModel):
	learner_profile: Any = ""
	messages: Any
	use_search: bool = True
	top_k: int = 5
	external_resources: Optional[str] = None
	mode: str = "general"  # "general" or "exercise"
	exercise_context: Optional[dict] = None  # {"plan": {...}, "sheet_snapshot": {...}}
	lifecycle: Optional[str] = None  # "exercise_completed" = the Finish reply (plan 12: no RAG)

	@field_validator("learner_profile")
	@classmethod
	def coerce_profile(cls, v: Any) -> Any:
		if isinstance(v, BaseModel):
			return v.model_dump()
		if isinstance(v, Mapping):
			return dict(v)
		return v


class AITutorChatbot(BaseAgent):
	name: str = "AITutorChatbot"

	def __init__(self, model: Any, *, search_rag_manager: Optional[SearchRagManager] = None):
		super().__init__(model=model, system_prompt=ai_tutor_chatbot_system_prompt, jsonalize_output=False)
		self.search_rag_manager = search_rag_manager

	def chat(self, payload: TutorChatPayload | Mapping[str, Any] | str, trace_session: Optional[TraceSession] = None):
		if not isinstance(payload, TutorChatPayload):
			payload = TutorChatPayload.model_validate(payload)

		data = payload.model_dump()
		messages = data.get("messages")
		msg_count = len(messages) if isinstance(messages, list) else 0
		history_text = _stringify_history(messages)
		query = _last_user_query(messages)
		mode = data.get("mode", "general")
		lesson = (data.get("exercise_context") or {}) if mode != "exercise" else {}
		topic = str(lesson.get("topic") or "").strip()
		search_query = f"{topic}: {query}" if topic and query else query

		logger.info("TUTOR    chat starting (mode=%s, messages=%d, use_search=%s)", mode, msg_count, data.get("use_search", True))

		external_context = data.get("external_resources") or ""
		# Plan 12: the Finish reply gets no web search or RAG.
		if self.search_rag_manager is not None and query and data.get("lifecycle") != "exercise_completed":
			try:
				if data.get("use_search", True):
					logger.info("TUTOR    RAG web search + retrieval for query: %.80s", search_query)
					docs = self.search_rag_manager.invoke(search_query)
				else:
					logger.info("TUTOR    RAG vectorstore retrieval for query: %.80s", search_query)
					docs = self.search_rag_manager.retrieve(search_query, k=max(1, int(data.get("top_k", 5))))
				doc_count = len(docs) if docs else 0
				logger.info("TUTOR    RAG returned %d documents", doc_count)
				context = format_docs(docs)
				if context:
					external_context = f"{external_context}\n{context}" if external_context else context
			except Exception as e:
				logger.warning("TUTOR    RAG failed, continuing without external context: %s", e)

		# Select task prompt based on mode
		exercise_ctx = data.get("exercise_context") or {}

		if mode == "exercise":
			task_prompt = ai_tutor_exercise_task_prompt
			input_vars = {
				"learner_profile": data.get("learner_profile", ""),
				"messages": history_text,
				"external_resources": external_context,
				"exercise_plan": json.dumps(exercise_ctx.get("plan", {})),
				"sheet_snapshot": json.dumps(exercise_ctx.get("sheet_snapshot", {})),
				"selection": json.dumps(exercise_ctx.get("selection")),
				"current_step": json.dumps(exercise_ctx.get("current_step")),
			}
			# After the review the formulas are no longer secret: drop the guard (G7/D-08 change).
			if exercise_ctx.get("review_done"):
				input_vars.update(formula_line="", formula_rule=exercise_review_done_rule, forbidden_formula="")
			else:
				forbidden = exercise_ctx.get("forbidden_formula") or ""
				input_vars.update(formula_line=exercise_formula_line + forbidden,
				                  formula_rule=exercise_formula_rule, forbidden_formula=forbidden)
		else:
			task_prompt = ai_tutor_chatbot_task_prompt
			input_vars = {
				"learner_profile": data.get("learner_profile", ""),
				"messages": history_text,
				"external_resources": external_context,
				"lesson_context": (f"Current lesson: {topic}. Scope: {lesson.get('scope_note', '')}. "
				                   "Questions without a named function are about this lesson.") if topic else "",
			}

		if mode != "exercise":
			raw_reply = self.invoke(input_vars, task_prompt=task_prompt)
			return {"response": raw_reply, "tool_calls": []}

		# Exercise mode: plain text reply, then the formula post-check (D-08).
		lang_messages = self._build_messages(input_vars, task_prompt=task_prompt)
		if trace_session is not None:
			with trace_session.span("AITutorChatbot", "chat_exercise") as rec:
				rec.set_input(lang_messages)
				ai_message = self._model.invoke(lang_messages)
				rec.set_response(ai_message)
				text = str(ai_message.text)
				rec.set_parsed(text)
		else:
			text = str(self._model.invoke(lang_messages).text)
		return {"response": guard_reply(text, input_vars["forbidden_formula"]), "tool_calls": []}


def chat_with_tutor_with_llm(
	llm: Any,
	messages: Optional[Sequence[Mapping[str, Any]]] | str = None,
	learner_profile: Any = "",
	*,
	search_rag_manager: Optional[SearchRagManager] = None,
	use_search: bool = True,
	top_k: int = 5,
	mode: str = "general",
	exercise_context: Optional[dict] = None,
	trace_session: Optional[TraceSession] = None,
	lifecycle: Optional[str] = None,
):
	"""Convenience helper to run an AI tutor chat turn with optional RAG.

	- If a SearchRagManager is provided and use_search=True, performs web search + retrieval.
	- If provided and use_search=False, performs vectorstore-only retrieval.
	- If not provided, replies without external context.
	"""
	agent = AITutorChatbot(llm, search_rag_manager=search_rag_manager)
	payload = {
		"learner_profile": learner_profile,
		"messages": messages,
		"use_search": use_search,
		"top_k": top_k,
		"mode": mode,
		"exercise_context": exercise_context,
		"lifecycle": lifecycle,
	}
	return agent.chat(payload, trace_session=trace_session)
