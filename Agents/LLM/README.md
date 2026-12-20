# agentverse/llm

LLM provider abstraction + routing — library-owned.

| File | Contents |
|---|---|
| `provider.py` | `LLMProvider` Protocol (`generate`, `stream`, `embed`, `count_tokens`), `LLMRequest`/`LLMResponse`/`LLMStreamChunk`; adapter stubs: OpenAI, Anthropic, Gemini, Ollama, Azure, Bedrock, LiteLLM, `MockProvider` (testing). |
| `router.py` | `ModelRouter` — alias resolution, fallback chains, route rules (cost-tier/conditions). |
| `factory.py` | `LLMProviderFactory` — `"openai:gpt-4o"` spec → provider instance. |

`AgentConfig.model` is an alias resolved by the router; fallbacks are
configured globally in `agentverse.yaml`.
