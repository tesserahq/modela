from datetime import UTC, datetime

import httpx
from openai import OpenAI
from pydantic_ai.models.openai import (
    OpenAIChatModel,
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from app.config import get_settings
from app.inference.adapters.base import BaseProviderAdapter
from app.schemas.provider import (
    LiveProviderModel,
    ParameterSpec,
    ProviderModelSchema,
    ProviderParameters,
)

OPENAI_MODELS_URL = "https://api.openai.com/v1/models"


class OpenAIProviderAdapter(BaseProviderAdapter):
    provider_id = "openai"
    provider_name = "OpenAI"
    # OpenAI's /v1/models also lists embeddings, whisper, tts, moderation,
    # dall-e, etc. — these prefixes scope the catalog check to chat models.
    model_id_prefixes = ("gpt", "o")
    parameters = ProviderParameters(
        temperature=ParameterSpec(default=1.0, min=0.0, max=2.0),
        top_p=ParameterSpec(default=1.0, min=0.0, max=1.0),
    )

    # Grouped by family, newest first. When adding a new model, insert it into
    # its family group rather than appending to the end, so the model picker
    # stays grouped. Retired ids are removed; ids with an announced shutdown
    # stay until then, so ModelConfigs still using them keep their pricing.
    _models = [
        ProviderModelSchema(
            id="gpt-6.3-astra",
            name="GPT-6.3 Astra",
            description="Flagship model, best for complex reasoning and coding.",
        ),
        ProviderModelSchema(
            id="gpt-6.2-sol",
            name="GPT-6.2 Sol",
            description="Everyday and agentic work, balancing capability and cost.",
        ),
        ProviderModelSchema(
            id="gpt-6.1-terra",
            name="GPT-6.1 Terra",
            description="Fast and efficient, good at visual tasks.",
        ),
        ProviderModelSchema(
            id="gpt-6-luna",
            name="GPT-6 Luna",
            description="Cheapest, best for high-volume, cost-sensitive tasks.",
        ),
        ProviderModelSchema(
            id="gpt-4.1",
            name="GPT-4.1",
            description="Shuts down on January 14, 2027. Use GPT-6 Luna instead.",
        ),
        ProviderModelSchema(
            id="gpt-4.1-mini",
            name="GPT-4.1 Mini",
            description="Shuts down on January 14, 2027. Use GPT-6 Luna instead.",
        ),
        ProviderModelSchema(
            id="gpt-4o",
            name="GPT-4o",
            description="Shuts down on January 14, 2027. Use GPT-6 Luna instead.",
        ),
        ProviderModelSchema(
            id="gpt-4o-mini",
            name="GPT-4o Mini",
            description="Shuts down on January 14, 2027. Use GPT-6 Luna instead.",
        ),
    ]

    _embedding_models = [
        ProviderModelSchema(id="text-embedding-3-small", name="Text Embedding 3 Small"),
        ProviderModelSchema(id="text-embedding-3-large", name="Text Embedding 3 Large"),
    ]

    def create_model(
        self, model_name: str, api_key: str | None = None
    ) -> OpenAIChatModel | OpenAIResponsesModel:
        key = api_key if api_key is not None else get_settings().openai_api_key
        if not key:
            raise ValueError("OPENAI_API_KEY is not configured")
        provider = OpenAIProvider(api_key=key)
        model = OpenAIChatModel(model_name, provider=provider)
        if not model.profile.get(
            "openai_chat_function_tools_require_reasoning_off", False
        ):
            return model
        # Chat Completions refuses tools, structured output included, while a
        # model reasons. Turn reasoning off where the model allows it; the
        # models that always reason need the Responses API.
        if model.profile.get("openai_supports_reasoning_effort_none", False):
            return OpenAIChatModel(
                model_name, provider=provider, settings=ModelSettings(thinking=False)
            )
        # Unlike Chat Completions, it stores prompts and answers unless told not to.
        return OpenAIResponsesModel(
            model_name,
            provider=provider,
            settings=OpenAIResponsesModelSettings(openai_store=False),
        )

    def create_embeddings(
        self, model_name: str, texts: list[str], api_key: str | None = None
    ) -> list[list[float]]:
        key = api_key if api_key is not None else get_settings().openai_api_key
        if not key:
            raise ValueError("OPENAI_API_KEY is not configured")
        client = OpenAI(api_key=key)
        response = client.embeddings.create(model=model_name, input=texts)
        return [item.embedding for item in response.data]

    def list_models(self) -> list[ProviderModelSchema]:
        return self._models

    def list_embedding_models(self) -> list[ProviderModelSchema]:
        return self._embedding_models

    def fetch_live_model_ids(self) -> list[LiveProviderModel]:
        key = get_settings().openai_api_key
        if not key:
            raise ValueError("OPENAI_API_KEY is not configured")

        response = httpx.get(
            OPENAI_MODELS_URL,
            headers={"Authorization": f"Bearer {key}"},
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
        return [
            LiveProviderModel(
                id=item["id"],
                created_at=datetime.fromtimestamp(item["created"], tz=UTC),
            )
            for item in payload.get("data", [])
        ]
