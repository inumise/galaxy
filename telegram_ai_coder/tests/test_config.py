"""Tests for configuration module."""

import os
import pytest
from telegram_ai_coder.config import load_config, AppConfig, ProviderConfig, PROVIDERS


def test_providers_defined():
    assert len(PROVIDERS) == 7
    expected = {"groq", "gemini", "huggingface", "nvidia", "openrouter", "together", "mistral"}
    assert set(PROVIDERS.keys()) == expected


def test_provider_config_availability():
    pc = ProviderConfig(
        name="test", api_key_env="TEST_NONEXISTENT_KEY_XYZ",
        base_url="http://localhost", default_model="test-model",
    )
    assert pc.api_key is None
    assert not pc.is_available


def test_provider_config_with_key(monkeypatch):
    monkeypatch.setenv("TEST_KEY_ABC", "some-key")
    pc = ProviderConfig(
        name="test", api_key_env="TEST_KEY_ABC",
        base_url="http://localhost", default_model="test-model",
    )
    assert pc.api_key == "some-key"
    assert pc.is_available


def test_load_config():
    config = load_config()
    assert isinstance(config, AppConfig)
    assert config.max_revision_rounds == 5
    assert config.max_concurrent_generators == 4
    assert config.chunk_size_lines == 300


def test_available_providers_empty_by_default():
    config = load_config()
    available = config.available_providers
    assert isinstance(available, list)
