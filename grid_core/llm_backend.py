"""LLM backend abstraction extracted from grid_agent.py.

Runtime flags/clients are read from grid_agent through ``_agent()`` so tests
that monkeypatch grid_agent symbols and the CLI refresh path keep working.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from rich.prompt import Prompt

from grid_context import compress_messages_with_info
from grid_core.errors import note_swallowed
from grid_core.prompt import (
    apply_prompt_cache_markers as _apply_prompt_cache_markers,
    get_prompt_settings as _get_prompt_settings,
    prompt_cache_plan as _prompt_cache_plan,
)
from grid_core.provider_presets import (
    OPENAI_COMPATIBLE_BACKENDS,
    OPENAI_PROVIDER_KEY_FIELDS,
    OPENAI_PROVIDER_KEY_URLS,
    OPENAI_PROVIDER_LABELS,
)
from grid_core.text import estimate_tokens
from grid_core.tokenizer import record_token_usage as _record_token_usage


def _agent():
    import grid_agent

    return grid_agent


class LLMBackend:
    def __init__(self, backend_type: str, model: str, base_url: str):
        self.type = backend_type
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.last_usage = {"input": 0, "output": 0}
        self.last_cache_usage = {"cached_input": 0, "calls": 0}
        self.last_cache_plan: Dict[str, Any] = {}
        cfg = _agent().load_config()
        self.compress_context = bool(
            (cfg.get("life") or {}).get("compress_context", False)
        )
        # Gemma 4 and some other local models default to a long thinking
        # phase. GRID's tool-calling prompt is large, so thinking can push a
        # normal turn past the stream timeout. Off by default; opt in with
        # "think": true.
        self.think = bool(cfg.get("think", False))
        # Magnitude defaults some models (Gemma 4 12B, Bonsai 27B) to high
        # hidden reasoning that can consume the entire reply budget. GRID
        # explicitly sends reasoning_effort="none" unless configured otherwise.
        self.reasoning_effort = (
            _agent()._magnitude_reasoning_effort_from_config(cfg)
            if backend_type == "magnitude"
            else ""
        )
        try:
            self.stream_timeout = max(
                30, int(cfg.get("stream_timeout_seconds", 900))
            )
        except (TypeError, ValueError):
            self.stream_timeout = 900
        self._init_client()

    def reset_usage(self):
        self.last_usage = {"input": 0, "output": 0}
        self.last_cache_usage = {"cached_input": 0, "calls": 0}

    def _add_usage(self, input_tokens: int = 0, output_tokens: int = 0):
        if input_tokens:
            self.last_usage["input"] += int(input_tokens)
        if output_tokens:
            self.last_usage["output"] += int(output_tokens)

    def _init_client(self):
        if self.type in OPENAI_COMPATIBLE_BACKENDS:
            if not _agent().HAS_OPENAI:
                _agent().console.print("[red][x] 'openai' package required. Restart GRID with --install-missing to install it automatically.[/red]")
                sys.exit(1)
            cfg = _agent().load_config()
            key_name = OPENAI_PROVIDER_KEY_FIELDS.get(self.type, "")
            label = OPENAI_PROVIDER_LABELS.get(self.type, "_agent().OpenAI-compatible")
            key_url = OPENAI_PROVIDER_KEY_URLS.get(self.type, "")
            if key_name:
                api_key = cfg.get(key_name, "")
                if not api_key:
                    api_key = Prompt.ask(
                        f"  [bold yellow]Enter your {label} API key[/]", default=""
                    )
                    if api_key:
                        cfg[key_name] = api_key
                        _agent().save_config(cfg)
                    else:
                        _agent().console.print(
                            f"[red][x] {label} requires an API key. "
                            f"Get one at {key_url}[/red]"
                        )
                        sys.exit(1)
            elif self.type == "magnitude":
                # Local Magnitude ignores the key; remote Magnitude requires
                # its network.apiKey. Never prompt here.
                api_key = str(cfg.get("magnitude_api_key") or "").strip() or "magnitude-local"
            else:
                api_key = "lm-studio"
            self._client = _agent().OpenAI(base_url=self.base_url, api_key=api_key)
        else:
            if not _agent().HAS_OLLAMA:
                _agent().console.print("[red][x] 'ollama' package required. Restart GRID with --install-missing to install it automatically.[/red]")
                sys.exit(1)
            try:
                self._client = _agent()._ollama.Client(host=self.base_url)
            except Exception:
                if self.base_url:
                    os.environ["OLLAMA_HOST"] = self.base_url
                self._client = _agent()._ollama

    def _prompt_cache_plan(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        try:
            settings = _get_prompt_settings(_agent().load_config() or {})
            system_text = "\n".join(
                str(message.get("content") or "")
                for message in (messages or [])
                if isinstance(message, dict) and message.get("role") == "system"
            )
            return _prompt_cache_plan(
                settings, self.type, self.model, system_text[:8000]
            )
        except Exception:
            return {"enabled": False, "apply": False}

    def _prepare_openai_messages(
        self, messages: List[Dict[str, Any]]
    ) -> tuple:
        plan = self._prompt_cache_plan(messages or [])
        self.last_cache_plan = plan
        if (
            plan.get("apply")
            and str(plan.get("strategy") or "").lower() == "cache_control"
        ):
            return _apply_prompt_cache_markers(messages or [], plan), plan
        return messages, plan

    def _openai_request_extras(
        self,
        messages: Optional[List[Dict[str, Any]]] = None,
        plan: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        extra_body: Dict[str, Any] = {}
        if self.type == "magnitude" and self.reasoning_effort:
            # extra_body merges this at the JSON request top level and works
            # with older openai SDK releases that lack a reasoning_effort arg.
            extra_body["reasoning_effort"] = self.reasoning_effort
        plan = plan if isinstance(plan, dict) else self._prompt_cache_plan(messages or [])
        self.last_cache_plan = plan
        strategy = str(plan.get("strategy") or "openai").lower()
        if plan.get("apply") and strategy == "openai" and plan.get("key"):
            extra_body[str(plan.get("field") or "prompt_cache_key")] = plan["key"]
            extra_body[
                str(plan.get("retention_field") or "prompt_cache_retention")
            ] = plan.get("retention") or "in_memory"
        if not extra_body:
            return {}
        return {"extra_body": extra_body}

    def _observe_prompt_tokens(
        self,
        messages: List[Dict[str, Any]],
        prompt_tokens: Any,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        try:
            actual = int(prompt_tokens or 0)
        except (TypeError, ValueError):
            actual = 0
        if actual <= 0:
            return
        try:
            cfg = _agent().load_config() or {}
            raw = (
                (cfg.get("prompt") or {}).get("tokenizer")
                if isinstance(cfg.get("prompt"), dict)
                else {}
            )
            if not isinstance(raw, dict) or not bool(raw.get("calibrate_from_usage")):
                return
            pieces = []
            for message in messages or []:
                if not isinstance(message, dict):
                    continue
                content = message.get("content")
                if isinstance(content, list):
                    content = " ".join(
                        str(block.get("text") or "")
                        for block in content
                        if isinstance(block, dict)
                    )
                pieces.append(str(content or ""))
            if tools:
                pieces.append(json.dumps(tools, ensure_ascii=False))
            from grid_core.tokenizer import estimate_tokens as _estimate

            estimated = _estimate("\n".join(pieces))
            if estimated > 0:
                _record_token_usage(
                    self.type,
                    self.model,
                    estimated=estimated,
                    actual=actual,
                    config=cfg,
                )
        except Exception as exc:
            note_swallowed(exc)

    # ── Native tool calling (core tools only) ─────────────────────────
    #
    # The compact prompt describes core tools as native function schemas.
    # Deferred tools stay in the compact catalogue and are reached through
    # tool_search / tool_describe / tool_call.  Text-protocol parsing in the
    # orchestrator remains the fallback for servers or models that reject
    # native tools.

    @staticmethod
    def _field(obj: Any, key: str, default: Any = None) -> Any:
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    @staticmethod
    def _parse_tool_arguments(raw: Any) -> Dict[str, Any]:
        if isinstance(raw, dict):
            return dict(raw)
        if raw is None:
            return {}
        text = str(raw).strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    @classmethod
    def _call_from_parts(
        cls,
        name: str,
        raw_arguments: Any,
        call_id: str = "",
    ) -> Dict[str, Any]:
        if isinstance(raw_arguments, str):
            raw_text = raw_arguments
        elif raw_arguments is None:
            raw_text = ""
        else:
            try:
                raw_text = json.dumps(raw_arguments, ensure_ascii=False)
            except Exception:
                raw_text = str(raw_arguments)
        return {
            "id": str(call_id or f"call_{uuid.uuid4().hex[:12]}"),
            "name": str(name or ""),
            "arguments": cls._parse_tool_arguments(raw_arguments),
            "raw_arguments": raw_text,
        }

    @classmethod
    def _openai_calls_from_message(cls, message: Any) -> List[Dict[str, Any]]:
        calls: List[Dict[str, Any]] = []
        raw_calls = cls._field(message, "tool_calls", None) or []
        for raw in raw_calls:
            fn = cls._field(raw, "function", None) or {}
            name = cls._field(fn, "name", "") or ""
            arguments = cls._field(fn, "arguments", "")
            call_id = cls._field(raw, "id", "") or ""
            if name:
                calls.append(cls._call_from_parts(name, arguments, call_id))
        if not calls:
            legacy = cls._field(message, "function_call", None)
            if legacy:
                name = cls._field(legacy, "name", "") or ""
                if name:
                    calls.append(
                        cls._call_from_parts(
                            name, cls._field(legacy, "arguments", ""), ""
                        )
                    )
        return calls

    @classmethod
    def _ollama_calls_from_message(cls, message: Any) -> List[Dict[str, Any]]:
        calls: List[Dict[str, Any]] = []
        raw_calls = cls._field(message, "tool_calls", None) or []
        for raw in raw_calls:
            fn = cls._field(raw, "function", None) or {}
            name = cls._field(fn, "name", "") or cls._field(raw, "name", "") or ""
            arguments = cls._field(fn, "arguments", "")
            call_id = cls._field(raw, "id", "") or ""
            if name:
                calls.append(cls._call_from_parts(name, arguments, call_id))
        return calls

    @classmethod
    def _ollama_messages(cls, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        converted: List[Dict[str, Any]] = []
        for message in messages or []:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "user")
            if role in ("tool", "function"):
                item = {
                    "role": "tool",
                    "content": str(message.get("content") or ""),
                }
                tool_name = str(message.get("name") or "").strip()
                if tool_name:
                    item["tool_name"] = tool_name
                converted.append(item)
                continue
            item: Dict[str, Any] = {
                "role": role,
                "content": str(message.get("content") or ""),
            }
            calls = message.get("tool_calls")
            if isinstance(calls, list) and calls:
                ollama_calls = []
                for call in calls:
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function") if isinstance(call.get("function"), dict) else {}
                    name = str(fn.get("name") or call.get("name") or "").strip()
                    arguments = fn.get("arguments", call.get("arguments", {}))
                    if isinstance(arguments, str):
                        arguments = cls._parse_tool_arguments(arguments)
                    elif not isinstance(arguments, dict):
                        arguments = {}
                    if name:
                        ollama_calls.append(
                            {"function": {"name": name, "arguments": arguments}}
                        )
                if ollama_calls:
                    item["tool_calls"] = ollama_calls
            converted.append(item)
        return converted

    def _has_tool_protocol_messages(self, messages: List[Dict[str, Any]]) -> bool:
        for message in messages or []:
            if not isinstance(message, dict):
                continue
            if message.get("role") in ("tool", "function") or message.get("tool_calls"):
                return True
        return False

    def _prepare_native_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # Headroom's optional compressor does not understand tool-call
        # messages; keep the protocol intact and only compress plain chats.
        if self._has_tool_protocol_messages(messages):
            return messages
        prepared, info = compress_messages_with_info(
            messages, self.model, self.compress_context
        )
        self.last_compression = info
        return prepared

    def _usage_from_openai(
        self,
        payload: Any,
        messages: Optional[List[Dict[str, Any]]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        usage = self._field(payload, "usage", None)
        if usage is None:
            return
        prompt_tokens = self._field(usage, "prompt_tokens", 0) or 0
        completion_tokens = self._field(usage, "completion_tokens", 0) or 0
        if prompt_tokens or completion_tokens:
            self._add_usage(int(prompt_tokens), int(completion_tokens))
        if messages is not None and prompt_tokens:
            self._observe_prompt_tokens(messages, prompt_tokens, tools=tools)
        try:
            details = self._field(usage, "prompt_tokens_details", None)
            cached = (
                self._field(details, "cached_tokens", 0) if details is not None else 0
            ) or self._field(usage, "prompt_cache_hit_tokens", 0) or 0
            self.last_cache_usage["cached_input"] += int(cached or 0)
            self.last_cache_usage["calls"] += 1
        except Exception as exc:
            note_swallowed(exc)

    def supports_native_tools(self) -> bool:
        if self.type in OPENAI_COMPATIBLE_BACKENDS:
            return bool(_agent().HAS_OPENAI)
        return self.type == "ollama" and bool(_agent().HAS_OLLAMA)

    def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.1,
        stream_cb: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """One native-tool turn. Returns {content, tool_calls, finish_reason, error}."""
        prepared = self._prepare_native_messages(messages)
        if self.type in OPENAI_COMPATIBLE_BACKENDS:
            return self._openai_chat_with_tools(prepared, tools, temperature, stream_cb)
        return self._ollama_chat_with_tools(prepared, tools, temperature, stream_cb)

    def _openai_chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        temperature: float,
        stream_cb: Optional[Callable[[str], None]],
    ) -> Dict[str, Any]:
        request_messages, cache_plan = self._prepare_openai_messages(messages)
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": request_messages,
            "temperature": temperature,
            **self._openai_request_extras(messages, plan=cache_plan),
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        try:
            if stream_cb is None:
                resp = self._client.chat.completions.create(**kwargs)
                self._usage_from_openai(resp, messages, tools)
                choices = self._field(resp, "choices", None) or []
                if not choices:
                    return {"content": "", "tool_calls": [], "finish_reason": "", "error": ""}
                choice = choices[0]
                message = self._field(choice, "message", None)
                content = self._field(message, "content", "") or ""
                return {
                    "content": str(content),
                    "tool_calls": self._openai_calls_from_message(message),
                    "finish_reason": str(self._field(choice, "finish_reason", "") or ""),
                    "error": "",
                }

            stream = self._client.chat.completions.create(stream=True, **kwargs)
            text_parts: List[str] = []
            pending: Dict[int, Dict[str, Any]] = {}
            finish_reason = ""
            for chunk in stream:
                if _agent().Tools.cancel_token is not None and _agent().Tools.cancel_token.is_set():
                    break
                self._usage_from_openai(chunk, messages, tools)
                choices = self._field(chunk, "choices", None) or []
                if not choices:
                    continue
                choice = choices[0]
                finish_reason = str(
                    self._field(choice, "finish_reason", "") or finish_reason
                )
                delta = self._field(choice, "delta", None) or {}
                text = self._field(delta, "content", "")
                if text:
                    text_parts.append(str(text))
                    try:
                        stream_cb(str(text))
                    except Exception as exc:
                        note_swallowed(exc)
                for raw in self._field(delta, "tool_calls", None) or []:
                    index = int(self._field(raw, "index", 0) or 0)
                    entry = pending.setdefault(
                        index, {"id": "", "name": "", "arguments": ""}
                    )
                    call_id = self._field(raw, "id", "")
                    if call_id:
                        entry["id"] = str(call_id)
                    fn = self._field(raw, "function", None) or {}
                    name = self._field(fn, "name", "")
                    if name:
                        if not entry["name"]:
                            entry["name"] = str(name)
                        elif name != entry["name"] and not entry["name"].endswith(str(name)):
                            entry["name"] += str(name)
                    arguments = self._field(fn, "arguments", "")
                    if arguments:
                        entry["arguments"] += str(arguments)
                legacy = self._field(delta, "function_call", None)
                if legacy:
                    entry = pending.setdefault(
                        0, {"id": "", "name": "", "arguments": ""}
                    )
                    name = self._field(legacy, "name", "")
                    if name and not entry["name"]:
                        entry["name"] = str(name)
                    arguments = self._field(legacy, "arguments", "")
                    if arguments:
                        entry["arguments"] += str(arguments)
            calls = [
                self._call_from_parts(
                    entry.get("name", ""),
                    entry.get("arguments", ""),
                    entry.get("id", ""),
                )
                for _index, entry in sorted(pending.items())
                if entry.get("name")
            ]
            return {
                "content": "".join(text_parts),
                "tool_calls": calls,
                "finish_reason": finish_reason,
                "error": "",
            }
        except Exception as e:
            hint = _agent()._magnitude_error_hint(self.type, self.base_url, e)
            return {
                "content": f"[Error] LLM call failed: {e}{hint}",
                "tool_calls": [],
                "finish_reason": "",
                "error": f"{e}{hint}",
            }

    def _ollama_chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        temperature: float,
        stream_cb: Optional[Callable[[str], None]],
    ) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": self._ollama_messages(messages),
            "options": {"temperature": temperature, "num_ctx": _agent().OLLAMA_NUM_CTX},
            "think": self.think,
        }
        if tools:
            kwargs["tools"] = tools
        try:
            if stream_cb is None:
                resp = self._client.chat(**kwargs)
                if hasattr(resp, "get"):
                    data = resp
                elif hasattr(resp, "model_dump"):
                    data = resp.model_dump()
                else:
                    data = dict(resp)
                self._add_usage(
                    int(data.get("prompt_eval_count", 0) or 0),
                    int(data.get("eval_count", 0) or 0),
                )
                message = data.get("message") or {}
                return {
                    "content": str(message.get("content") or ""),
                    "tool_calls": self._ollama_calls_from_message(message),
                    "finish_reason": str(data.get("done_reason") or ""),
                    "error": "",
                }

            kwargs["stream"] = True
            text_parts: List[str] = []
            calls: List[Dict[str, Any]] = []
            prompt_tokens = 0
            output_tokens = 0
            for part in self._client.chat(**kwargs):
                if _agent().Tools.cancel_token is not None and _agent().Tools.cancel_token.is_set():
                    break
                if hasattr(part, "model_dump"):
                    part = part.model_dump()
                prompt_tokens = int(part.get("prompt_eval_count", prompt_tokens) or prompt_tokens)
                output_tokens = int(part.get("eval_count", output_tokens) or output_tokens)
                message = part.get("message") or {}
                text = message.get("content") or ""
                if text:
                    text_parts.append(str(text))
                    try:
                        stream_cb(str(text))
                    except Exception as exc:
                        note_swallowed(exc)
                calls.extend(self._ollama_calls_from_message(message))
            self._add_usage(prompt_tokens, output_tokens)
            return {
                "content": "".join(text_parts),
                "tool_calls": calls,
                "finish_reason": "",
                "error": "",
            }
        except Exception as e:
            hint = _agent()._magnitude_error_hint(self.type, self.base_url, e)
            return {
                "content": f"[Error] LLM call failed: {e}{hint}",
                "tool_calls": [],
                "finish_reason": "",
                "error": f"{e}{hint}",
            }

    def chat(self, messages: List[Dict], temperature: float = 0.7) -> str:
        messages, compression_info = compress_messages_with_info(
            messages, self.model, self.compress_context
        )
        self.last_compression = compression_info
        try:
            if self.type in OPENAI_COMPATIBLE_BACKENDS:
                request_messages, cache_plan = self._prepare_openai_messages(messages)
                resp = self._client.chat.completions.create(
                    model=self.model, messages=request_messages,
                    temperature=temperature,
                    **self._openai_request_extras(messages, plan=cache_plan),
                )
                usage = getattr(resp, "usage", None)
                if usage is not None:
                    self._usage_from_openai(resp, messages)
                return resp.choices[0].message.content or ""
            resp = self._client.chat(
                model=self.model, messages=messages,
                options={"temperature": temperature, "num_ctx": _agent().OLLAMA_NUM_CTX},
                think=self.think,
            )
            self._add_usage(
                resp.get("prompt_eval_count", 0),
                resp.get("eval_count", 0),
            )
            self._observe_prompt_tokens(messages, resp.get("prompt_eval_count", 0))
            return resp["message"]["content"]
        except Exception as e:
            hint = _agent()._magnitude_error_hint(self.type, self.base_url, e)
            return f"[Error] LLM call failed: {e}{hint}"

    def chat_stream(self, messages: List[Dict], temperature: float = 0.7):
        import queue
        import threading
        messages, compression_info = compress_messages_with_info(
            messages, self.model, self.compress_context
        )
        self.last_compression = compression_info
        chunks = queue.Queue()
        state = {"error": "", "done": False}

        def _run():
            try:
                if self.type in OPENAI_COMPATIBLE_BACKENDS:
                    request_messages, cache_plan = self._prepare_openai_messages(messages)
                    stream = self._client.chat.completions.create(
                        model=self.model, messages=request_messages,
                        temperature=temperature, stream=True,
                        **self._openai_request_extras(messages, plan=cache_plan),
                    )
                    for chunk in stream:
                        if _agent().Tools.cancel_token is not None and _agent().Tools.cancel_token.is_set():
                            break
                        usage = getattr(chunk, "usage", None)
                        if usage is not None:
                            self._usage_from_openai(chunk, messages)
                        delta = chunk.choices[0].delta.content or ""
                        if delta:
                            chunks.put(delta)
                else:
                    stream = self._client.chat(
                        model=self.model, messages=messages,
                        options={"temperature": temperature, "num_ctx": _agent().OLLAMA_NUM_CTX},
                        stream=True,
                        think=self.think,
                    )
                    prompt_tokens = 0
                    output_tokens = 0
                    for part in stream:
                        if _agent().Tools.cancel_token is not None and _agent().Tools.cancel_token.is_set():
                            break
                        prompt_tokens = part.get("prompt_eval_count", prompt_tokens) or prompt_tokens
                        output_tokens = part.get("eval_count", output_tokens) or output_tokens
                        delta = part.get("message", {}).get("content", "")
                        if delta:
                            chunks.put(delta)
                    self._add_usage(prompt_tokens, output_tokens)
            except Exception as e:
                state["error"] = str(e) + _agent()._magnitude_error_hint(
                    self.type, self.base_url, e
                )
            finally:
                state["done"] = True
                chunks.put(None)

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        deadline = time.monotonic() + self.stream_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                yield (
                    f"[Stream Error: LLM response timed out "
                    f"({self.stream_timeout}s). Try a smaller/faster model, "
                    "set \"think\": false, or raise stream_timeout_seconds.]"
                )
                return
            try:
                item = chunks.get(timeout=min(0.2, remaining))
            except queue.Empty:
                if state["done"] and chunks.empty():
                    break
                continue
            if item is None:
                break
            yield item
        if state["error"]:
            yield f"[Stream Error: {state['error']}]"

    @staticmethod
    def fetch_models(backend_type: str, base_url: str) -> List[str]:
        models = []
        if backend_type in OPENAI_COMPATIBLE_BACKENDS:
            if not _agent().HAS_OPENAI:
                return []
            try:
                ak = "lm-studio"
                cfg = _agent().load_config()
                key_name = OPENAI_PROVIDER_KEY_FIELDS.get(backend_type, "")
                if key_name:
                    ak = str(cfg.get(key_name) or "").strip() or "missing-key"
                elif backend_type == "magnitude":
                    ak = str(cfg.get("magnitude_api_key") or "").strip() or "magnitude-local"
                client = _agent().OpenAI(base_url=base_url, api_key=ak)
                for m in client.models.list():
                    models.append(m.id)
            except Exception as e:
                hint = _agent()._magnitude_error_hint(backend_type, base_url, e)
                _agent().console.print(f"  [dim red]{backend_type} error: {e}{hint}[/dim red]")
            return models

        # ── Ollama ────────────────────────────────────────────────────
        if not _agent().HAS_OLLAMA:
            return []

        def _extract(raw) -> list:
            out = []
            raw_models = raw.get("models", []) if hasattr(raw, "get") else (raw.models if hasattr(raw, "models") else [])
            for m in raw_models:
                name = m.get("name") or m.get("model") if hasattr(m, "get") else getattr(m, "model", None) or getattr(m, "name", None)
                if name:
                    out.append(name)
            return out

        try:
            cli = _agent()._ollama.Client(host=base_url)
            raw = cli.list()
            models = _extract(raw)
            if models:
                return models
        except AttributeError:
            pass
        except Exception as e:
            _agent().console.print(f"  [dim red]Ollama Client error: {e}[/dim red]")

        try:
            if base_url:
                os.environ["OLLAMA_HOST"] = base_url
            raw = _agent()._ollama.list()
            models = _extract(raw)
        except Exception as e:
            _agent().console.print(f"  [dim red]Ollama module error: {e}[/dim red]")

        return models

    @staticmethod
    def fetch_openrouter_pricing(base_url: str) -> dict:
        """Fetch OpenRouter model pricing. Returns dict of model_id -> {prompt, completion}."""
        pricing = {}
        try:
            url = base_url.rstrip("/") + "/models"
            if _agent().HAS_REQUESTS:
                resp = _agent()._requests.get(url, timeout=10)
                if resp.status_code == 200:
                    for m in resp.json().get("data", []):
                        pid = m.get("id", "")
                        p = m.get("pricing", {})
                        prompt_cost = float(p.get("prompt", 0)) * 1_000_000
                        completion_cost = float(p.get("completion", 0)) * 1_000_000
                        pricing[pid] = (prompt_cost, completion_cost)
        except Exception as exc:
            note_swallowed(exc)
        return pricing
