"""Pick the model client from the environment."""

from __future__ import annotations

import os

from saans.llm import ModelClient
from saans.llm.fake import FakeModelClient
from saans.llm.sagemaker import SageMakerChatClient


class ModelNotConfigured(RuntimeError):
    """No real model is configured for a deployed API (fakes run only in tests and local development)."""


def get_model_client() -> ModelClient:
    """SageMaker MedGemma when ``MEDGEMMA_ENDPOINT`` is set. The deterministic fake only outside Lambda."""
    local = os.environ.get("MEDGEMMA_OLLAMA_MODEL")
    if local and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        from saans.llm.ollama import OllamaChatClient

        return OllamaChatClient(local, os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    endpoint = os.environ.get("MEDGEMMA_ENDPOINT")
    if endpoint:
        return SageMakerChatClient(endpoint, region=os.environ.get("AWS_REGION", "ap-southeast-2"))
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        raise ModelNotConfigured("MEDGEMMA_ENDPOINT is not set")
    return FakeModelClient()


def get_clinical_client() -> ModelClient | None:
    """MedGemma for the advisory clinical opinion, straight from its SageMaker endpoint.

    ``None`` means not connected (no ``MEDGEMMA_ENDPOINT``): the assessment says so instead of inventing one."""
    local = os.environ.get("MEDGEMMA_OLLAMA_MODEL")
    endpoint = os.environ.get("MEDGEMMA_ENDPOINT")
    if not (local or endpoint):
        return None
    return get_model_client()
