"""Use only the selected endpoint's exact model for auto image routing."""

import httpx
import pytest

from agent import image_routing, model_metadata_http
from agent.auxiliary_client import scoped_runtime_main
from gateway.run import GatewayRunner


@pytest.fixture
def catalog(monkeypatch):
    calls = []
    rows = [
        {"id": "see", "architecture": {"input_modalities": ["text", "image"]}},
        {"id": "blind", "input_modalities": ["text"]},
        {"id": "alias", "capabilities": {"vision": True}},
        {"id": "vendor/other", "input_modalities": ["image", "text"]},
        {"id": "ambiguous", "capabilities": {"vision": True}, "input_modalities": ["text"]},
        {"id": "twice", "capabilities": {"vision": False}},
        {"id": "twice", "capabilities": {"vision": True}},
        {"id": "malformed", "input_modalities": ["image", 1]},
        {"id": "flag", "capabilities": {"vision": "false"}},
        {"id": "disabled", "enabled": False, "capabilities": {"vision": True}},
    ]

    def respond(request):
        calls.append((str(request.url), request.headers.get("authorization")))
        if request.url.host == "second.example.test":
            return httpx.Response(200, json={"data": [{"id": "see", "input_modalities": ["text"]}]})
        return httpx.Response(200, json={"data": rows})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr("agent.models_dev.get_model_capabilities", lambda *a, **kw: None)
    monkeypatch.setattr("agent.model_metadata._endpoint_model_metadata_cache", {})
    monkeypatch.setattr("agent.model_metadata._endpoint_model_metadata_cache_time", {})
    return calls


BASE = "https://selected.example.test/v1"
CFG = {"providers": {"selected": {"api": BASE, "discover_models": True}}}


def route(model):
    return dict(provider="custom", requested_provider="selected", model=model, base_url=BASE, api_key="example")


def test_gateway_and_tool_use_selected_endpoint_not_saved_default(catalog):
    from tools.vision_tools import _native_tool_result_images

    runner = object.__new__(GatewayRunner)
    runner._resolve_session_agent_runtime = lambda **kw: ("see", route("see"))
    cfg = {**CFG, "model": {"provider": "openai", "base_url": "https://default.example.test/v1"}}
    assert runner._decide_image_input_mode(session_key="test", user_config=cfg) == "native"
    with scoped_runtime_main(route("alias")):
        assert _native_tool_result_images("custom", "alias", cfg)
    assert catalog == [(BASE + "/models", "Bearer example")]


def test_exact_ids_never_borrow_other_entries(catalog):
    for model, expected in [("see", True), ("blind", False), ("alias", True), ("vendor/other", True),
                            ("other", None), ("see-extra", None), ("ambiguous", None), ("twice", None),
                            ("disabled", False), ("malformed", None), ("flag", None)]:
        with scoped_runtime_main(route(model)):
            assert image_routing._lookup_supports_vision("custom", model, CFG) is expected, model
    assert len(catalog) == 1


def test_discovery_respects_route_and_explicit_choices(catalog):
    with scoped_runtime_main(route("see")):
        assert image_routing.decide_image_input_mode("custom", "see", CFG, requested_provider="other") == "text"
        for entry in [{"discover_models": False}, {"enabled": False}, {"api": "https://another.example.test/v1"},
                      {"models": {"see": {"supports_vision": False}}}]:
            cfg = {"providers": {"selected": {"api": BASE, **entry}}}
            assert image_routing.decide_image_input_mode("custom", "see", cfg) == "text"
        assert image_routing.decide_image_input_mode("custom", "see", {**CFG, "auxiliary": {"vision": {"model": "other"}}}) == "text"
        with model_metadata_http.offline():
            assert image_routing.decide_image_input_mode("custom", "see", CFG) == "text"
    assert not catalog


def test_switching_named_endpoints_with_the_same_model_id(catalog):
    second = "https://second.example.test/v1"
    cfg = {**CFG, "custom_providers": [{"name": "second", "base_url": second}]}
    with scoped_runtime_main(route("see")):
        assert image_routing.decide_image_input_mode("custom", "see", cfg) == "native"
        with scoped_runtime_main({**route("see"), "requested_provider": "custom:second", "base_url": second}):
            assert image_routing.decide_image_input_mode("custom", "see", cfg) == "text"
        assert image_routing.decide_image_input_mode("custom", "see", cfg) == "native"
    assert [url for url, _ in catalog] == [BASE + "/models", second + "/models"]
