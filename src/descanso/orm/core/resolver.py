"""Loading of models and their relationships through steps of a session.

Loading is written as generators yielding calls of methods and receiving
their responses, so the same code serves sync and async sessions:
execute a generator with `run()` or `run_async()`.
"""

from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Protocol, TypeVar

from descanso.orm.core._access import is_missing, read
from descanso.orm.core.assemble._plan import LoadingPlan
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    GroupingError,
    MissingRelatedError,
    MissingSourceError,
    MissingStepError,
    OneResultError,
    PrimaryKeySourceError,
    StepCycleError,
    UnmappedTypeError,
)
from descanso.orm.core.fetch.keys import KeyArgument
from descanso.orm.core.fetch.steps import (
    PageReader,
    SelectSpec,
    SourceSpec,
    StepSpec,
)

_T = TypeVar("_T")
_ResponseT = TypeVar("_ResponseT")
_ItemT = TypeVar("_ItemT")


class StepCall(Protocol):
    """Source or select bound to a client: calls its method."""

    @property
    def spec(self) -> StepSpec[object]:
        raise NotImplementedError

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError


@dataclass(frozen=True)
class Call:
    """Call of a method requested by loading, send back its response."""

    step: StepCall
    args: Sequence[object]
    kwargs: Mapping[str, object]


Loading = Generator[Call, object, _T]

@dataclass(frozen=True)
class Found:
    """Primary keys of models for values of a key.

    `shared` tells if the result can be reused by other operations: it
    does not depend on `build_kwargs`.
    """

    keys: dict[object, list[object]]
    shared: bool


# requested values and keys found for them
Chunk = tuple[Sequence[object], list[object]]

# steps loading models by a key: (model, key) -> (step, argument)
StepIndex = Mapping[tuple[type, str], tuple[StepCall, KeyArgument]]


def run(loading: Loading[_T]) -> _T:
    """Execute loading calling sync methods."""
    try:
        call = next(loading)
    except StopIteration as stop:
        return stop.value
    while True:
        response = call.step.call(call.args, call.kwargs)
        try:
            call = loading.send(response)
        except StopIteration as stop:
            return stop.value


async def run_async(loading: Loading[_T]) -> _T:
    """Execute loading calling async methods."""
    try:
        call = next(loading)
    except StopIteration as stop:
        return stop.value
    while True:
        response = await call.step.call_async(call.args, call.kwargs)
        try:
            call = loading.send(response)
        except StopIteration as stop:
            return stop.value


def read_pages(
    step: StepCall,
    reader: PageReader,
    extract: Callable[[object], Sequence[_ItemT]],
) -> Loading[list[_ItemT]]:
    """Return items of all pages, they are extracted from every response
    before the next call.
    """
    items: list[_ItemT] = []
    while (call := reader.next_call()) is not None:
        response = yield Call(step, *call)
        reader.accept(response)
        items.extend(extract(response))
    return items


class Resolver:
    """Loading of models and their relationships through steps.

    `index` finds the step loading a model by a key. Loaded models are
    kept in `identity_map`.
    """

    def __init__(
        self,
        registry: Registry,
        identity_map: IdentityMap,
        index: StepIndex,
    ) -> None:
        self.registry = registry
        self.identity_map = identity_map
        self._index = index

    def plan(
        self,
        model: type[_T],
        roots: Sequence[object] = (),
    ) -> LoadingPlan[_T]:
        """Return the plan loading relationships of the models.

        Fails if a relationship of the model has no step.
        """
        check_sources(self.registry, [model], self._index)
        plan = LoadingPlan(self.registry, self.identity_map, model)
        plan.add_roots(roots)
        return plan

    def load(self, plan: LoadingPlan[_T]) -> Loading[list[_T]]:
        """Request related models of the plan, return its root models.

        Call `plan.commit()` to store loaded models.
        """
        while (request := plan.next_request()) is not None:
            found = yield from self.find(
                plan, request.mapper, request.key, request.values,
            )
            plan.accept(request, found.keys, shared=found.shared)
        return plan.result()

    def complete(
        self,
        spec: SourceSpec[object],
        response: _ResponseT,
    ) -> Loading[_ResponseT]:
        """Load relationships and put known models into the response."""
        plan = self.plan(spec.model, spec.models(response))
        roots = yield from self.load(plan)
        result = spec.with_models(response, roots)
        plan.commit()
        return result

    def get(self, model: type[_T], key: object) -> Loading[_T | None]:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        mapper = self._mapper(model)
        if (model, mapper.primary_key) not in self._index:
            raise PrimaryKeySourceError(model, mapper.primary_key)
        plan = self.plan(model)
        found = yield from self.find(plan, mapper, mapper.primary_key, [key])
        if not found.keys.get(key):
            if not plan.has_new_models():
                plan.commit()
            return None
        plan.add_roots([plan.model(mapper, key)])
        roots = yield from self.load(plan)
        plan.commit()
        return roots[0]

    def load_roots(
        self,
        model: type[_T],
        models: Sequence[object],
    ) -> Loading[list[_T]]:
        """Load relationships of root models, return the models to use."""
        plan = self.plan(model, models)
        roots = yield from self.load(plan)
        plan.commit()
        return roots

    def load_found(
        self,
        spec: SelectSpec[_T],
        keys: Sequence[object],
        *,
        one: bool = False,
    ) -> Loading[list[_T]]:
        """Load models for keys found by the select and their relationships.

        If `one` is true, exactly one model must be found.
        """
        plan = self.plan(spec.model)
        models = yield from self.resolve(plan, spec, keys)
        if one and len(models) != 1:
            raise OneResultError(spec.name, len(models))
        roots = yield from self.load(plan)
        plan.commit()
        return roots

    def resolve(
        self,
        plan: LoadingPlan[_T],
        spec: SelectSpec[object],
        keys: Sequence[object],
    ) -> Loading[list[object]]:
        """Return models for keys found by the select, add them as roots.

        Order and repeats of keys are kept.
        """
        mapper = self._mapper(spec.model)
        next_key = spec.resolve_by or mapper.primary_key
        resolved = yield from self.find(plan, mapper, next_key, keys)
        check_resolved(mapper, next_key, keys, resolved.keys)
        models = [
            plan.model(mapper, primary_key)
            for key in keys
            for primary_key in resolved.keys[key]
        ]
        plan.add_roots(models)
        return models

    def find(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: str,
        values: Sequence[object],
    ) -> Loading[Found]:
        """Return primary keys of models for values of the key.

        Known models are not requested, fetched models are given to the
        plan.
        """
        step, argument = self._index[mapper.cls, key]
        known: dict[object, list[object]] = {}
        if key == mapper.primary_key:
            known = {
                value: [value]
                for value in values
                if plan.model(mapper, value) is not None
            }
            values = [value for value in values if value not in known]
        spec = step.spec
        if not values:
            fetched = Found({}, shared=True)
        elif isinstance(spec, SelectSpec):
            fetched = yield from self._select(
                plan, mapper, key, values, step, argument, spec,
            )
        elif isinstance(spec, SourceSpec):
            fetched = yield from self._source(
                plan, mapper, key, values, step, argument, spec,
            )
        else:
            raise TypeError(spec)
        return Found({**known, **fetched.keys}, shared=fetched.shared)

    def _source(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: str,
        values: Sequence[object],
        step: StepCall,
        argument: KeyArgument,
        spec: SourceSpec[object],
    ) -> Loading[Found]:
        found: dict[object, list[object]] = {}
        for chunk in argument.chunks(values):
            reader = PageReader(
                spec, {argument.name: argument.value(chunk)},
            )
            models = yield from read_pages(step, reader, spec.models)
            plan.take(mapper, models)
            for model in models:
                primary_key = mapper.identity(model)
                if key == mapper.primary_key:
                    found[primary_key] = [primary_key]
                    continue
                value = (
                    chunk[0] if argument.single
                    else group_value(spec, model, key)
                )
                found.setdefault(value, []).append(primary_key)
        return Found(found, shared=spec.call.is_static)

    def _select(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: str,
        values: Sequence[object],
        step: StepCall,
        argument: KeyArgument,
        spec: SelectSpec[object],
    ) -> Loading[Found]:
        name = (spec.name, key)
        known = {
            value: list(keys)
            for value in values
            if (keys := plan.transition(name, value)) is not None
        }
        unknown = [value for value in values if value not in known]
        found, ungrouped = yield from self._search(
            step, argument, spec, key, unknown,
        )
        transitions = {**known, **found}
        next_key = spec.resolve_by or mapper.primary_key
        keys = [item for items in transitions.values() for item in items]
        keys += [item for _, items in ungrouped for item in items]
        resolved = yield from self.find(plan, mapper, next_key, keys)
        check_resolved(mapper, next_key, keys, resolved.keys)
        result = {
            value: [
                primary_key
                for item in items
                for primary_key in resolved.keys[item]
            ]
            for value, items in transitions.items()
        }
        by_models = ModelGroups(spec, key)
        for chunk, items in ungrouped:
            by_models.request(chunk)
            for item in items:
                by_models.add(item, [
                    (plan.model(mapper, primary_key), primary_key)
                    for primary_key in resolved.keys[item]
                ])
        for value, primary_keys in by_models.primary_keys.items():
            result.setdefault(value, []).extend(primary_keys)
        static = spec.call.is_static
        plan.add_transitions(name, found, shared=static)
        plan.add_transitions(
            name, by_models.complete(), shared=static and resolved.shared,
        )
        return Found(result, shared=static and resolved.shared)

    def _search(
        self,
        step: StepCall,
        argument: KeyArgument,
        spec: SelectSpec[object],
        key: str,
        values: Sequence[object],
    ) -> Loading[tuple[dict[object, list[object]], list[Chunk]]]:
        """Return found keys by values and found keys of chunks of values.

        Values of keys of chunks are read from models later.
        """
        found: dict[object, list[object]] = {}
        ungrouped: list[Chunk] = []
        for chunk in argument.chunks(values):
            reader = PageReader(
                spec, {argument.name: argument.value(chunk)},
            )
            if spec.group_by is not None:
                pairs = yield from read_pages(
                    step, reader, partial(spec.groups, key=key),
                )
                found.update(grouped(chunk, pairs))
            elif argument.single:
                keys = yield from read_pages(step, reader, spec.found_keys)
                found[chunk[0]] = keys
            else:
                keys = yield from read_pages(step, reader, spec.found_keys)
                ungrouped.append((chunk, keys))
        return found, ungrouped

    def _mapper(self, model: type) -> Mapper:
        mapper = self.registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        return mapper


def grouped(
    values: Sequence[object],
    pairs: Sequence[tuple[object, object]],
) -> dict[object, list[object]]:
    """Return found keys of the requested values.

    Keys of other values are skipped: they belong to another request.
    """
    result: dict[object, list[object]] = {value: [] for value in values}
    for group, found in pairs:
        if group in result:
            result[group].append(found)
    return result


class ModelGroups:
    """Found keys and primary keys grouped by values read from models.

    Register requested values with `request()` before their found keys.
    A found key with models of one value is a complete transition of the
    value. Models of a found key with different values are grouped
    separately, such values are not complete transitions.
    """

    def __init__(self, spec: SelectSpec[object], key: str) -> None:
        self._spec = spec
        self._key = key
        self.primary_keys: dict[object, list[object]] = {}
        self._found: dict[object, list[object]] = {}
        self._split: set[object] = set()
        self._requested: set[object] = set()

    def request(self, values: Sequence[object]) -> None:
        """Take values requested by the call returning next found keys."""
        self._requested = set(values)
        self._found.update({value: [] for value in values})

    def add(
        self,
        found: object,
        models: Sequence[tuple[object, object]],
    ) -> None:
        """Group models of a found key, they are pairs with primary keys.

        Models of values not requested by the call are skipped.
        """
        values = [
            group_value(self._spec, model, self._key) for model, _ in models
        ]
        pairs = [
            (value, primary_key)
            for value, (_, primary_key) in zip(values, models, strict=True)
            if value in self._requested
        ]
        for value, primary_key in pairs:
            self.primary_keys.setdefault(value, []).append(primary_key)
        if len(set(values)) == 1:
            if values[0] in self._requested:
                self._found[values[0]].append(found)
        else:
            self._split.update(value for value, _ in pairs)

    def complete(self) -> dict[object, list[object]]:
        """Return found keys of requested values without split keys."""
        return {
            value: found
            for value, found in self._found.items()
            if value not in self._split
        }


def group_value(spec: StepSpec[object], model: object, key: str) -> object:
    """Return the value of the key of a model to group it by."""
    value = read(model, key)
    if value is None or is_missing(value):
        raise GroupingError(spec.name, key)
    return value


def check_resolved(
    mapper: Mapper,
    key: str,
    keys: Sequence[object],
    resolved: Mapping[object, Sequence[object]],
) -> None:
    """Fail if a key found by a select has no models."""
    for item in keys:
        if not resolved.get(item):
            raise MissingRelatedError(mapper.cls, key, item)


def check_sources(
    registry: Registry,
    models: Sequence[type],
    index: Mapping[tuple[type, str], object],
) -> None:
    """Fail if a relationship of the models cannot be loaded."""
    for model in models:
        if registry.mapper_for(model) is None:
            raise UnmappedTypeError(model)
    for owner, relationship in registry.reachable(models):
        target = relationship.target
        if (target.cls, relationship.target_key) not in index:
            raise MissingSourceError(
                owner.cls,
                ".".join(relationship.path),
                target.cls,
                relationship.target_key,
            )


def check_chains(
    registry: Registry,
    selects: Sequence[SelectSpec[object]],
    index: StepIndex,
) -> None:
    """Fail if keys found by a select cannot be resolved to models."""
    for spec in selects:
        mapper = registry.mapper_for(spec.model)
        if mapper is None:
            raise UnmappedTypeError(spec.model)
        keys: list[str] = []
        current: StepSpec[object] = spec
        while isinstance(current, SelectSpec):
            key = current.resolve_by or mapper.primary_key
            if key in keys:
                cycle = [*keys[keys.index(key):], key]
                raise StepCycleError(spec.model, cycle)
            if (spec.model, key) not in index:
                raise MissingStepError(
                    current.name, spec.model, [*keys, key],
                )
            keys.append(key)
            current = index[spec.model, key][0].spec
