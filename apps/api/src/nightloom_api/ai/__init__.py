"""AI providers: each user's own model API keys (see docs/ARCHITECTURE.md, AI providers).

Nightloom ships no model and no shared key. A user adds a provider (a preset
such as OpenAI or Anthropic, or a local model server the operator allowed),
pastes their key, tests it and picks a model. Keys are encrypted at rest
(:mod:`.crypto`) and only the worker decrypts them, to call the provider
(:mod:`.client`).
"""
