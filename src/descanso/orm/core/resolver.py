"""Loading of models and their relationships through steps of a session.

Loading is written as generators yielding calls of methods, so the same
code serves sync and async sessions, see `descanso.orm.core.execution`.
Independent requests are gathered, so they may run concurrently, results
are applied in the same order anyway.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple, TypeVar

from descanso.orm.core._access import is_missing, read
from descanso.orm.core._key import Key
from descanso.orm.core.assemble._plan import LoadingPlan
from descanso.orm.core.assemble._queue import FetchRequest
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.paths import key_value
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    GroupingError,
    KeySourceError,
    MissingRelatedError,
    MissingSourceError,
    MissingStepError,
    NotUniqueKeyError,
    OneResultError,
    StepCycleError,
    UnmappedTypeError,
)
from descanso.orm.core.execution import Call, Loading, StepCall, gather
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


@dataclass(frozen=True)
class Found:
    """Primary keys of models for values of a key.

    `models` are new models returned by `LoadingPlan.take()`, in order of
    fetching.
    """

    keys: dict[object, list[object]]
    models: list[object]


# requested values and keys found for them
Chunk = tuple[Sequence[object], list[object]]

# steps loading models by a key: (model, key) -> (step, argument)
StepIndex = Mapping[tuple[type, Key], tuple[StepCall, KeyArgument]]


class Fetched(NamedTuple):
    """Result of a candidate with its position in the level."""

    position: int
    request: FetchRequest
    found: Found


class ChunkModel(NamedTuple):
    """Model fetched for a chunk of values of a key.

    `value` is the value of the key the model belongs to.
    """

    model: object
    primary_key: object
    value: object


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
        extracted = extract(response)
        reader.accept(response, len(extracted))
        items.extend(extracted)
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
        *,
        concurrent: bool = False,
    ) -> None:
        """`concurrent` requests related models of different target models
        of a level together, otherwise they are requested one by one in
        order of the level.
        """
        self.registry = registry
        self.identity_map = identity_map
        self._index = index
        self._concurrent = concurrent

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
        while (level := plan.next_level()) is not None:
            if self._concurrent:
                branches = yield from gather([
                    self._branch(plan, candidates)
                    for candidates in by_target(level)
                ])
                fetched = sorted(
                    (item for branch in branches for item in branch),
                    key=lambda item: item.position,
                )
            else:
                fetched = yield from self._branch(plan, list(enumerate(level)))
            for item in fetched:
                plan.accept(item.request, item.found.keys, item.found.models)
        return plan.result()

    def _branch(
        self,
        plan: LoadingPlan[_T],
        candidates: Sequence[tuple[int, FetchRequest]],
    ) -> Loading[list[Fetched]]:
        """Fetch models for candidates one by one.

        Models fetched for a candidate are not requested by next ones.
        """
        fetched: list[Fetched] = []
        for index, candidate in candidates:
            request = plan.start(candidate)
            if request is None:
                continue
            found = yield from self.find(
                plan, request.mapper, request.key, request.values,
            )
            fetched.append(Fetched(index, request, found))
        return fetched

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

    def get(
        self,
        model: type[_T],
        value: object,
        by: Key | None = None,
    ) -> Loading[_T | None]:
        """Return the model by a value of its primary or unique key `by`.

        Known models are returned without requests. A missing model of
        a unique key is remembered until the identity map is cleared.
        """
        mapper = self._mapper(model)
        key = mapper.primary_key if by is None else by
        if not mapper.is_unique(key):
            raise NotUniqueKeyError(model, key)
        value = key_value(value, key)
        known = self.known(model, key, value)
        if known is not None or self.identity_map.is_absent(model, key, value):
            return known
        if (model, key) not in self._index:
            raise KeySourceError(model, key)
        plan = self.plan(model)
        found = yield from self.find(plan, mapper, key, [value])
        primary_keys = found.keys.get(value)
        # other fetched models are loaded and stored too
        plan.include(mapper, found.models)
        if primary_keys:
            plan.add_roots([plan.model(mapper, primary_keys[0])])
        roots = yield from self.load(plan)
        plan.commit()
        if roots:
            return roots[0]
        if key != mapper.primary_key:
            self.identity_map.add_absent(model, key, value)
        return None

    def known(self, model: type[_T], key: Key, value: object) -> _T | None:
        """Return the stored model by a value of its primary or unique key."""
        primary_key = (
            value if key == self._mapper(model).primary_key
            else self.identity_map.find_unique(model, key, value)
        )
        if primary_key is None:
            return None
        return self.identity_map.find(model, primary_key)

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
        plan.include(mapper, resolved.models)
        plan.add_roots(models)
        return models

    def find(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: Key,
        values: Sequence[object],
    ) -> Loading[Found]:
        """Return primary keys of models for values of the key.

        Models known by a primary or unique key are not requested, fetched
        models are given to the plan.
        """
        step, argument = self._index[mapper.cls, key]
        known: dict[object, list[object]] = {}
        if mapper.is_unique(key):
            known = known_keys(plan, mapper, key, values)
            values = [value for value in values if value not in known]
        spec = step.spec
        if not values:
            fetched = Found({}, [])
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
        keys = fetched.keys
        if mapper.is_unique(key):
            # a model may have another value than the requested one
            keys = {
                value: matching(plan, mapper, key, value, items)
                for value, items in keys.items()
            }
        return Found({**known, **keys}, fetched.models)

    def _source(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: Key,
        values: Sequence[object],
        step: StepCall,
        argument: KeyArgument,
        spec: SourceSpec[object],
    ) -> Loading[Found]:
        grouping = Grouping(mapper, key, argument)
        found = Found({}, [])
        if not self._concurrent:
            yield from self._source_chunks(
                plan, step, spec, grouping, values, found,
            )
            return found
        chunks = [
            source_chunk(step, spec, grouping, chunk)
            for chunk in argument.chunks(values)
        ]
        for models in (yield from gather(chunks)):
            grouping.take(plan, models, found)
        return found

    def _source_chunks(
        self,
        plan: LoadingPlan[_T],
        step: StepCall,
        spec: SourceSpec[object],
        grouping: "Grouping",
        values: Sequence[object],
        found: Found,
    ) -> Loading[None]:
        """Request chunks one by one, add their models to `found`.

        Models of a chunk are checked before the next one is requested.
        Values of a unique key found by previous chunks are not requested.
        """
        mapper, key = grouping.mapper, grouping.key
        for chunk in grouping.argument.chunks(values):
            missing = list(chunk)
            if mapper.is_unique(key):
                known = known_keys(plan, mapper, key, chunk)
                found.keys.update(known)
                missing = [value for value in chunk if value not in known]
            if missing:
                models = yield from source_chunk(step, spec, grouping, missing)
                grouping.take(plan, models, found)

    def _select(
        self,
        plan: LoadingPlan[_T],
        mapper: Mapper,
        key: Key,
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
        plan.add_transitions(name, found)
        transitions = {**known, **found}
        next_key = spec.resolve_by or mapper.primary_key
        keys = [item for items in transitions.values() for item in items]
        keys += [item for _, items in ungrouped for item in items]
        resolved = yield from self.find(plan, mapper, next_key, keys)
        check_resolved(mapper, next_key, keys, resolved.keys)
        result = {
            value: primary_keys_of(items, resolved.keys)
            for value, items in transitions.items()
        }
        for chunk, items in ungrouped:
            models = [
                (primary_key, plan.model(mapper, primary_key))
                for primary_key in primary_keys_of(items, resolved.keys)
            ]
            result.update(by_model_field(spec, mapper, key, chunk, models))
        return Found(result, resolved.models)

    def _search(
        self,
        step: StepCall,
        argument: KeyArgument,
        spec: SelectSpec[object],
        key: Key,
        values: Sequence[object],
    ) -> Loading[tuple[dict[object, list[object]], list[Chunk]]]:
        """Return found keys by values and found keys of chunks of values.

        Values of keys of chunks are read from models later.
        """
        found: dict[object, list[object]] = {}
        ungrouped: list[Chunk] = []
        chunks = argument.chunks(values)
        if spec.group_by is not None:
            pairs = yield from gather([
                read_pages(
                    step,
                    chunk_reader(spec, argument, chunk),
                    partial(spec.groups, key=key),
                )
                for chunk in chunks
            ])
            for chunk, chunk_pairs in zip(chunks, pairs, strict=True):
                found.update(grouped(chunk, chunk_pairs))
            return found, ungrouped
        keys = yield from gather([
            read_pages(
                step, chunk_reader(spec, argument, chunk), spec.found_keys,
            )
            for chunk in chunks
        ])
        for chunk, chunk_keys in zip(chunks, keys, strict=True):
            if argument.single:
                found[chunk[0]] = chunk_keys
            else:
                ungrouped.append((chunk, chunk_keys))
        return found, ungrouped

    def _mapper(self, model: type) -> Mapper:
        mapper = self.registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        return mapper


def chunk_reader(
    spec: StepSpec[object],
    argument: KeyArgument,
    chunk: Sequence[object],
) -> PageReader:
    """Return the reader of all pages of the call for the chunk of values."""
    return PageReader(spec, {argument.name: argument.value(chunk)})


def by_target(
    level: Sequence[FetchRequest],
) -> list[list[tuple[int, FetchRequest]]]:
    """Return candidates of the level by their target models with indexes.

    Candidates of different target models are independent.
    """
    result: dict[Mapper, list[tuple[int, FetchRequest]]] = {}
    for index, candidate in enumerate(level):
        result.setdefault(candidate.mapper, []).append((index, candidate))
    return list(result.values())


@dataclass(frozen=True)
class Grouping:
    """How models fetched by a key are grouped."""

    mapper: Mapper
    key: Key
    argument: KeyArgument

    def entry(
        self,
        spec: SourceSpec[object],
        chunk: Sequence[object],
        model: object,
    ) -> ChunkModel:
        # a model found by a unique key is grouped by its own value
        mapper = self.mapper
        primary_key = mapper.identity(model)
        if self.key == mapper.primary_key:
            value = primary_key
        elif self.argument.single and not mapper.is_unique(self.key):
            value = chunk[0]
        else:
            value = model_value(spec, mapper, model, self.key)
        return ChunkModel(model, primary_key, value)

    def take(
        self,
        plan: LoadingPlan[_T],
        models: Sequence[ChunkModel],
        found: Found,
    ) -> None:
        """Give models of a chunk to the plan and add them to `found`."""
        mapper = self.mapper
        found.models.extend(plan.take(mapper, [item.model for item in models]))
        for item in models:
            if item.value is not None:
                found.keys.setdefault(item.value, []).append(item.primary_key)


def source_chunk(
    step: StepCall,
    spec: SourceSpec[object],
    grouping: Grouping,
    chunk: Sequence[object],
) -> Loading[list[ChunkModel]]:
    """Return models of all pages of a chunk of values."""
    reader = chunk_reader(spec, grouping.argument, chunk)
    models = yield from read_pages(step, reader, spec.models)
    return [grouping.entry(spec, chunk, model) for model in models]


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


def primary_keys_of(
    keys: Sequence[object],
    resolved: Mapping[object, Sequence[object]],
) -> list[object]:
    """Return primary keys of models of found keys in their order."""
    return [primary_key for key in keys for primary_key in resolved[key]]


def by_model_field(
    spec: SelectSpec[object],
    mapper: Mapper,
    key: Key,
    values: Sequence[object],
    models: Sequence[tuple[object, object]],
) -> dict[object, list[object]]:
    """Return primary keys of models by their values of the key.

    `models` are pairs of a primary key and a model. Only the requested
    values are returned, models of other values belong to other calls.
    """
    result: dict[object, list[object]] = {value: [] for value in values}
    for primary_key, model in models:
        value = model_value(spec, mapper, model, key)
        if value in result:
            result[value].append(primary_key)
    return result


def model_value(
    spec: StepSpec[object],
    mapper: Mapper,
    model: object,
    key: Key,
) -> object | None:
    """Return the value of the key of a model found by it.

    A model without a value of a unique key gets None, it is found by
    other keys only.
    """
    if key == mapper.primary_key:
        return mapper.identity(model)
    if mapper.is_unique(key):
        return mapper.unique_value(model, key)
    return group_value(spec, model, key)


def group_value(spec: StepSpec[object], model: object, key: Key) -> object:
    """Return the value of the key of a model to group it by."""
    names = key if isinstance(key, tuple) else (key,)
    values = [read(model, name) for name in names]
    if any(value is None or is_missing(value) for value in values):
        raise GroupingError(spec.name, key)
    return tuple(values) if isinstance(key, tuple) else values[0]


def matching(
    plan: LoadingPlan[_T],
    mapper: Mapper,
    key: Key,
    value: object,
    primary_keys: Sequence[object],
) -> list[object]:
    """Return the primary key of the model having the value of a unique key.

    The list is empty if no model among `primary_keys` has the value.
    """
    expected = plan.primary_key(mapper, key, value)
    return [expected] if expected in primary_keys else []


def known_keys(
    plan: LoadingPlan[_T],
    mapper: Mapper,
    key: Key,
    values: Sequence[object],
) -> dict[object, list[object]]:
    """Return primary keys of known models by values of a unique key.

    Values known to have no model get an empty list.
    """
    result: dict[object, list[object]] = {}
    for value in values:
        primary_key = plan.primary_key(mapper, key, value)
        if primary_key is not None:
            result[value] = [primary_key]
        elif plan.is_absent(mapper, key, value):
            result[value] = []
    return result


def check_resolved(
    mapper: Mapper,
    key: Key,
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
    index: Mapping[tuple[type, Key], object],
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
        keys: list[Key] = []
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
