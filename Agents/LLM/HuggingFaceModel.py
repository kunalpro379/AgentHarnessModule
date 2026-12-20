from __future__ import annotations

import time
from typing import Any

from Agents.Types.Messages import ModelResponse, Usage
from .Model import ModelProvider
from .ResponseParsing import response_from_text


class ScriptedModel(ModelProvider):
    name = "scripted"

    def __init__(self, replies: list[str | ModelResponse] | None = None):
        self.replies = list(replies or [])
        self.calls: list[tuple[list[dict], list[dict]]] = []
        self.last_prompt = ""

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        self.calls.append((messages, tools))
        self.last_prompt = self.render(messages, tools)
        if not self.replies:
            return ModelResponse(text="(scripted model has no more replies)")
        item = self.replies.pop(0)
        if isinstance(item, ModelResponse):
            return item
        return response_from_text(item)


class LocalHuggingFaceModel(ModelProvider):
    name = "huggingface"

    def __init__(self, model_id: str, device: str = "cpu", max_new_tokens: int = 1024,
                 dtype: str | None = None, **kwargs: Any):
        self.model_id = model_id
        self.device = device
        self.max_new_tokens = max_new_tokens
        self._dtype = dtype
        self.last_prompt = ""
        self.last_latency_s = 0.0
        self._model = None
        self._tokenizer = None

    def warmup(self) -> None:
        self._load()

    def _load(self) -> None:
        if self._model is not None:
            return
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        dtype = getattr(torch, self._dtype) if self._dtype else torch.float32
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_id)
        self._model = AutoModelForCausalLM.from_pretrained(
            self.model_id, torch_dtype=dtype).to(self.device)
        self._model.eval()

    def render(self, messages: list[dict], tools: list[dict]) -> str:
        if self._tokenizer is None:
            self._load()
        kwargs: dict[str, Any] = {"tokenize": False, "add_generation_prompt": True}
        if tools:
            kwargs["tools"] = tools
        try:
            return self._tokenizer.apply_chat_template(messages, **kwargs)
        except Exception:
            kwargs.pop("tools", None)
            return self._tokenizer.apply_chat_template(messages, **kwargs)

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        import torch
        self._load()
        self.last_prompt = self.render(messages, tools)
        ids = self._tokenizer(self.last_prompt, return_tensors="pt").input_ids.to(self.device)
        t0 = time.perf_counter()
        with torch.no_grad():
            out = self._model.generate(
                ids, max_new_tokens=self.max_new_tokens, do_sample=False,
                pad_token_id=self._tokenizer.eos_token_id)
        new = out[0, ids.shape[1]:]
        text = self._tokenizer.decode(new, skip_special_tokens=False)
        lt = "<" + "|"
        markers = (lt + "im_end" + "|" + ">", lt + "eot_id" + "|" + ">",
                   lt + "endoftext" + "|" + ">")
        for marker in markers:
            text = text.split(marker)[0]
        self.last_latency_s = time.perf_counter() - t0
        resp = response_from_text(text.strip(), Usage(int(ids.shape[1]), int(new.shape[0])))
        resp.raw = text
        return resp