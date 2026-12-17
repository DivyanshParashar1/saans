"""Pick the model client from the environment."""

from __future__ import annotations

import os

from saans.llm import ModelClient
from saans.llm.fake import FakeModelClient
from saans.llm.sagemaker import SageMakerChatClient


def get_model_client() -> ModelClient:
    """SageMaker MedGemma when ``MEDGEMMA_ENDPOINT`` is set, otherwise the deterministic fake."""
    endpoint = os.environ.get("MEDGEMMA_ENDPOINT")
    if endpoint:
        return SageMakerChatClient(endpoint, region=os.environ.get("AWS_REGION", "ap-southeast-2"))
    return FakeModelClient()
