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
from typing import (
    Generic,
    Iterable as TypingIterable,
    Mapping as TypingMapping,
    Sequence as TypingSequence,
    TypeVar,
)

import pytest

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
