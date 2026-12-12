from dataclasses import replace
from typing import Any

import pytest

from descanso import Loader
from descanso.fields import EXTRA_RESPONSE_TYPE
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest
from descanso.response import HttpResponse
from descanso.transformers.response import (
    BodyModelLoad,
    JsonLoad,
    KeepResponse,
)


def test_keep_response(spec):
    json_load = KeepResponse(need_body=True)
    response = HttpResponse(
        status_code=200,
        status_text="OK",
        body='{"x": 1}',
    )
    response2 = json_load.transform_response(
        spec,
        [],
        [],
        {},
        HttpRequest(),
        response,
    )
    assert str(json_load)
    assert response2 == HttpResponse(
        status_code=200,
        status_text="OK",
        body=response,
    )


def test_json_load(spec):
    json_load = JsonLoad()
    response = HttpResponse(
        status_code=200,
        status_text="OK",
        body='{"x": 1}',
    )
    response = json_load.transform_response(
        spec,
        [],
        [],
        {},
        HttpRequest(),
        response,
    )
    assert str(json_load)
    assert response == HttpResponse(
        status_code=200,
        status_text="OK",
        body={"x": 1},
    )


class Model:
    pass


class StubLoader(Loader):
    def load(self, data: Any, class_: Any) -> Any:
        return ["stub", data, class_]


@pytest.mark.parametrize("type_hint", [Model, object, Any, HttpResponse])
def test_model_load(spec: MethodSpec, type_hint: object) -> None:
    model_load = BodyModelLoad(
        type_hint=type_hint,
        loader=StubLoader(),
    )
    response = HttpResponse(
        status_code=200,
        status_text="OK",
        body="x",
    )
    response = model_load.transform_response(
        spec,
        [],
        [],
        {},
        HttpRequest(),
        response,
    )
    assert str(model_load)
    assert response == HttpResponse(
        status_code=200,
        status_text="OK",
        body=["stub", "x", type_hint],
    )


@pytest.mark.parametrize(
    ("result_type", "extras", "expected_body"),
    [
        (Model, [], ["stub", "x", Model]),
        (object, [], "x"),
        (Any, [], "x"),
        (object, [(EXTRA_RESPONSE_TYPE, dict)], ["stub", "x", dict]),
        (HttpResponse, [(EXTRA_RESPONSE_TYPE, dict)], ["stub", "x", dict]),
        (Model, [(EXTRA_RESPONSE_TYPE, None)], ["stub", "x", None]),
        (
            Model,
            [(EXTRA_RESPONSE_TYPE, dict), (EXTRA_RESPONSE_TYPE, ...)],
            ["stub", "x", Model],
        ),
    ],
)
def test_model_load_resolves_return_type(
    spec: MethodSpec,
    result_type: object,
    extras: list[tuple[str, object]],
    expected_body: object,
) -> None:
    result = BodyModelLoad(loader=StubLoader()).transform_response(
        replace(spec, result_type=result_type),
        [],
        [],
        {},
        HttpRequest(extras=extras),
        HttpResponse(200, "OK", body="x"),
    )
    assert result.body == expected_body


@pytest.mark.parametrize("with_loader", [False, True])
def test_model_load_keeps_http_response(
    spec: MethodSpec,
    *,
    with_loader: bool,
) -> None:
    loader = StubLoader() if with_loader else None
    response = HttpResponse(200, "OK", body="x")
    result = BodyModelLoad(loader=loader).transform_response(
        replace(spec, result_type=HttpResponse),
        [],
        [],
        {},
        HttpRequest(),
        response,
    )
    assert result == HttpResponse(200, "OK", body=response)
