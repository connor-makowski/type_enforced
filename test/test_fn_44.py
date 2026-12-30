from collections import deque
from collections.abc import (
    Collection,
    Container,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
    MutableSequence,
    MutableSet,
    Sequence,
    Set as AbstractSet,
)
from dataclasses import dataclass
from typing import (
    Generic,
    Iterable as TypingIterable,
    Mapping as TypingMapping,
    Sequence as TypingSequence,
    TypeVar,
)

import pytest

import type_enforced
import type_enforced.enforcer as _enforcer_mod
import type_enforced.specialized as _specialized_mod
from type_enforced import Enforcer

T = TypeVar("T")


class Box(Generic[T]):
    def __init__(self, value: T):
        self.value = value


@Enforcer
def fn_iterable(values: Iterable[object]) -> None:
    pass


@Enforcer
def fn_typing_iterable(values: TypingIterable[int]) -> list[int]:
    return list(values)


@Enforcer
def fn_iterator(values: Iterator[int]) -> list[int]:
    return list(values)


@Enforcer
def fn_container(values: Container[int]) -> bool:
    return 1 in values


@Enforcer
def fn_collection(values: Collection[str]) -> int:
    return len(values)


@Enforcer
def fn_sequence(values: Sequence[int]) -> int:
    return len(values)


@Enforcer
def fn_typing_sequence(values: TypingSequence[str]) -> int:
    return len(values)


@Enforcer
def fn_mutable_sequence(values: MutableSequence[int]) -> int:
    return len(values)


@Enforcer
def fn_mapping(values: Mapping[str, int]) -> int:
    return len(values)


@Enforcer
def fn_typing_mapping(values: TypingMapping[str, int]) -> int:
    return len(values)


@Enforcer
def fn_mutable_mapping(values: MutableMapping[str, int]) -> int:
    return len(values)


@Enforcer
def fn_abstract_set(values: AbstractSet[int]) -> int:
    return len(values)


@Enforcer
def fn_mutable_set(values: MutableSet[int]) -> int:
    return len(values)


@Enforcer
def fn_frozenset(values: frozenset[int]) -> int:
    return len(values)


@Enforcer
def fn_deque(values: deque[int]) -> int:
    return len(values)


@Enforcer
def fn_generic_box(box: Box[int]) -> int:
    return box.value


def test_parameterized_collections_abc_and_generics():
    # Exact repro from issue #106
    fn_iterable([object()])
    fn_iterable((1, 2, 3))
    fn_iterable(x for x in range(3))

    # Generator is not prematurely exhausted by validation
    assert fn_typing_iterable(x for x in range(3)) == [0, 1, 2]
    assert fn_iterator(iter([10, 20])) == [10, 20]

    assert fn_container([1, 2, 3]) is True
    assert fn_collection({"a", "b"}) == 2
    assert fn_sequence([1, 2, 3]) == 3
    assert fn_sequence((1, 2)) == 2
    assert fn_typing_sequence(["a", "b"]) == 2
    assert fn_mutable_sequence([1, 2]) == 2
    assert fn_mapping({"a": 1}) == 1
    assert fn_typing_mapping({"a": 1}) == 1
    assert fn_mutable_mapping({"a": 1}) == 1
    assert fn_abstract_set(frozenset([1, 2])) == 2
    assert fn_mutable_set({1, 2}) == 2
    assert fn_frozenset(frozenset([1, 2])) == 2
    assert fn_deque(deque([1, 2])) == 2
    assert fn_generic_box(Box(42)) == 42


def test_parameterized_collections_abc_rejects_wrong_outer_type():
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_iterable(123)
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_iterator([1, 2, 3])
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_container(123)
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_collection(x for x in range(3))
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_sequence({1, 2, 3})
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_mutable_sequence((1, 2, 3))
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_mapping([("a", 1)])
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_abstract_set([1, 2])
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_mutable_set(frozenset([1, 2]))
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_frozenset({1, 2})
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_deque([1, 2])
    with pytest.raises(TypeError, match="Type mismatch"):
        fn_generic_box(42)


@pytest.fixture(params=[True, False], ids=["cpp", "python"])
def backend(request, monkeypatch):
    use_cpp = request.param
    if use_cpp and not type_enforced.has_cpp():
        pytest.skip("C++ backend not available")
    if not use_cpp:
        monkeypatch.setattr(_enforcer_mod, "_cpp", None)
        monkeypatch.setattr(_specialized_mod, "_cpp", None)
    return use_cpp


def test_abc_caching_unions_and_dataclass_both_backends(backend):
    @Enforcer
    def check_collection(values: Collection[int]) -> int:
        return len(values)

    @Enforcer
    def check_union(values: Iterable[int] | None) -> int:
        return 0 if values is None else len(list(values))

    @Enforcer
    def check_abc_union(values: Sequence[int] | Mapping[str, int]) -> int:
        return len(values)

    @Enforcer
    @dataclass
    class Bag:
        items: Collection[int]

    # Exercise ABC class cache across multiple distinct concrete types, then invalid
    assert check_collection([1, 2]) == 2
    assert check_collection((1, 2, 3)) == 3
    assert check_collection({1, 2}) == 2
    assert check_collection(frozenset([1])) == 1
    assert check_collection({"a": 1}) == 1
    with pytest.raises(TypeError, match="Type mismatch"):
        check_collection(x for x in range(2))
    with pytest.raises(TypeError, match="Type mismatch"):
        check_collection(123)

    # Parameterized ABC in unions
    assert check_union(None) == 0
    assert check_union([1, 2]) == 2
    assert check_union(x for x in range(3)) == 3
    with pytest.raises(TypeError, match="Type mismatch"):
        check_union(42)

    assert check_abc_union([1, 2]) == 2
    assert check_abc_union({"a": 1}) == 1
    with pytest.raises(TypeError, match="Type mismatch"):
        check_abc_union({1, 2})

    # Dataclass with ABC field across multiple concrete types
    assert len(Bag([1, 2]).items) == 2
    assert len(Bag((1, 2, 3)).items) == 3
    assert len(Bag({1}).items) == 1
    with pytest.raises(TypeError, match="Type mismatch"):
        Bag(123)


def test_many_positional_params_both_backends(backend):
    @Enforcer
    def sum10(
        a0: int,
        a1: int,
        a2: int,
        a3: int,
        a4: int,
        a5: int,
        a6: int,
        a7: int,
        a8: int,
        a9: int,
    ) -> int:
        return a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9

    @Enforcer
    def check10_none(
        a0: int,
        a1: int,
        a2: int,
        a3: int,
        a4: int,
        a5: int,
        a6: int,
        a7: int,
        a8: int,
        a9: int,
        *args,
        **kwargs,
    ) -> None:
        if a0 < 0:
            return 1  # intentional bad return

    assert sum10(0, 1, 2, 3, 4, 5, 6, 7, 8, 9) == 45
    # Keyword argument fallback
    assert sum10(0, 1, 2, 3, 4, 5, 6, 7, 8, a9=10) == 46
    with pytest.raises(TypeError):
        sum10("bad", 1, 2, 3, 4, 5, 6, 7, 8, 9)
    with pytest.raises(TypeError):
        sum10(0, 1, 2, 3, 4, 5, 6, 7, 8, "bad")
    with pytest.raises(TypeError):
        sum10(0, 1, 2, 3, 4, 5, 6, 7, 8, a9="bad")

    check10_none(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)
    check10_none(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, "extra", key="val")
    with pytest.raises(TypeError):
        check10_none(0, 1, 2, 3, 4, 5, 6, 7, 8, "bad")
    with pytest.raises(TypeError):
        check10_none(-1, 1, 2, 3, 4, 5, 6, 7, 8, 9)


def test_varargs_kwargs_fast_and_fallback_both_backends(backend):
    @Enforcer
    def fn_untyped_extra(a: int, b: int, c: int, *args, **kwargs) -> int:
        return a + b + c + len(args) + len(kwargs)

    @Enforcer
    def fn_typed_extra(
        a: int, b: int, c: int, *args: int, **kwargs: int
    ) -> int:
        return a + b + c + sum(args) + sum(kwargs.values())

    assert fn_untyped_extra(1, 2, 3) == 6
    assert fn_untyped_extra(1, 2, 3, "any", k="v") == 8
    with pytest.raises(TypeError):
        fn_untyped_extra(1, "bad", 3)

    assert fn_typed_extra(1, 2, 3) == 6
    assert fn_typed_extra(1, 2, 3, 4, 5, x=6) == 21
    with pytest.raises(TypeError):
        fn_typed_extra(1, 2, 3, "bad")
    with pytest.raises(TypeError):
        fn_typed_extra(1, 2, 3, x="bad")


def test_class_fast_init_and_inheritance_both_backends(backend):
    @Enforcer
    class Base:
        def __init__(self, a: int, b: str = "ok") -> None:
            self.a = a
            self.b = b

    class PlainChild(Base):
        pass

    @Enforcer
    class EnforcedChild(Base):
        def __init__(self, a: int, b: str, c: float) -> None:
            super().__init__(a, b)
            self.c = c

    @Enforcer
    class WideInit:
        def __init__(
            self,
            a0: int,
            a1: int,
            a2: int,
            a3: int,
            a4: int,
            a5: int,
            a6: int,
            a7: int,
            a8: int,
            a9: int,
        ) -> None:
            self.total = a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9

    obj = Base(1, "hi")
    assert (obj.a, obj.b) == (1, "hi")
    obj_kw = Base(a=2, b="kw")
    assert (obj_kw.a, obj_kw.b) == (2, "kw")
    with pytest.raises(TypeError):
        Base("bad", "hi")
    with pytest.raises(TypeError):
        Base(1, b=123)

    child = PlainChild(3, "sub")
    assert (child.a, child.b) == (3, "sub")
    with pytest.raises(TypeError):
        PlainChild("bad", "sub")

    ec = EnforcedChild(4, "ec", 1.5)
    assert (ec.a, ec.b, ec.c) == (4, "ec", 1.5)
    with pytest.raises(TypeError):
        EnforcedChild(4, "ec", "not_float")

    wide = WideInit(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)
    assert wide.total == 45
    with pytest.raises(TypeError):
        WideInit(0, 1, 2, 3, 4, 5, 6, 7, 8, "bad")


def test_nested_collections_and_first_sampling_both_backends(backend):
    @Enforcer
    def fn_list_tuple2(x: list[tuple[int, str]]) -> int:
        return len(x)

    @Enforcer
    def fn_list_tuple3(x: list[tuple[int, str, float]]) -> int:
        return len(x)

    @Enforcer
    def fn_list_dict(x: list[dict[str, int]]) -> int:
        return len(x)

    @Enforcer
    def fn_list_list(x: list[list[int]]) -> int:
        return len(x)

    @Enforcer(iterable_sample_pct="first")
    def fn_dict_first(x: dict[str, int]) -> int:
        return len(x)

    @Enforcer(iterable_sample_pct="first")
    def fn_set_first(x: set[int]) -> int:
        return len(x)

    assert fn_list_tuple2([(1, "a"), (2, "b")]) == 2
    with pytest.raises(TypeError):
        fn_list_tuple2([(1, "a"), (2, 3)])
    with pytest.raises(TypeError):
        fn_list_tuple2([(1, "a", 3.0)])

    assert fn_list_tuple3([(1, "a", 1.0), (2, "b", 2.0)]) == 2
    with pytest.raises(TypeError):
        fn_list_tuple3([(1, "a", 1.0), (2, "b", "bad")])
    with pytest.raises(TypeError):
        fn_list_tuple3([(1, "a")])

    assert fn_list_dict([{"a": 1}, {"b": 2}]) == 2
    with pytest.raises(TypeError):
        fn_list_dict([{"a": 1}, {"b": "bad"}])

    assert fn_list_list([[1, 2], [3, 4]]) == 2
    with pytest.raises(TypeError):
        fn_list_list([[1, 2], [3, "bad"]])

    assert fn_dict_first({}) == 0
    assert fn_dict_first({"a": 1}) == 1
    with pytest.raises(TypeError):
        fn_dict_first({"a": "bad"})
    with pytest.raises(TypeError):
        fn_dict_first({1: 2})

    assert fn_set_first(set()) == 0
    assert fn_set_first({1, 2}) == 2
    with pytest.raises(TypeError):
        fn_set_first({"bad"})
