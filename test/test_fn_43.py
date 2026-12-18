import sys
import typing
import pytest
import type_enforced


def test_typeform_pep747():
    if sys.version_info < (3, 15):
        pytest.skip("PEP 747 TypeForm requires Python 3.15+")

    from typing import Any, TypeForm

    @type_enforced.Enforcer
    def accept_typeform(t: TypeForm[int]) -> TypeForm[int]:
        return t

    @type_enforced.Enforcer
    def accept_bare_typeform(t: TypeForm) -> list[TypeForm[Any]]:
        return [t]

    assert accept_typeform(int) is int
    assert accept_typeform(bool) is bool
    assert accept_typeform(int | str) == (int | str)
    assert accept_bare_typeform(list[str]) == [list[str]]
    assert accept_bare_typeform(None) == [None]
    assert accept_bare_typeform(Any) == [Any]


def test_typeddict_closed_required_only():
    if sys.version_info < (3, 15):
        pytest.skip("PEP 728 TypedDict(closed=True) requires Python 3.15+")

    from typing import TypedDict

    class Point(TypedDict, closed=True):
        x: int
        y: int

    @type_enforced.Enforcer
    def accept_point(p: Point) -> Point:
        return p

    @type_enforced.Enforcer
    def accept_points(pts: list[Point]) -> list[Point]:
        return pts

    assert accept_point({"x": 1, "y": 2}) == {"x": 1, "y": 2}
    assert accept_points([{"x": 1, "y": 2}, {"x": 3, "y": 4}]) == [
        {"x": 1, "y": 2},
        {"x": 3, "y": 4},
    ]

    with pytest.raises(TypeError):
        accept_point({"x": 1, "y": 2, "z": 3})

    with pytest.raises(TypeError):
        accept_point({"x": 1})

    with pytest.raises(TypeError):
        accept_point({"x": "bad", "y": 2})

    with pytest.raises(TypeError):
        accept_points([{"x": 1, "y": 2}, {"x": 3, "y": 4, "z": 5}])


def test_typeddict_closed_with_optional():
    if sys.version_info < (3, 15):
        pytest.skip("PEP 728 TypedDict(closed=True) requires Python 3.15+")

    from typing import NotRequired, TypedDict

    class Config(TypedDict, closed=True):
        host: str
        port: NotRequired[int]

    @type_enforced.Enforcer
    def load_config(cfg: Config) -> Config:
        return cfg

    @type_enforced.Enforcer
    def load_configs(cfgs: list[Config]) -> list[Config]:
        return cfgs

    assert load_config({"host": "localhost"}) == {"host": "localhost"}
    assert load_config({"host": "localhost", "port": 8080}) == {
        "host": "localhost",
        "port": 8080,
    }
    assert load_configs([{"host": "a"}, {"host": "b", "port": 443}]) == [
        {"host": "a"},
        {"host": "b", "port": 443},
    ]

    with pytest.raises(TypeError):
        load_config({"host": "localhost", "extra": True})

    with pytest.raises(TypeError):
        load_config({"host": "localhost", "port": "8080"})

    with pytest.raises(TypeError):
        load_configs([{"host": "a", "unexpected": 1}])


def test_typeddict_extra_items():
    if sys.version_info < (3, 15):
        pytest.skip("PEP 728 TypedDict(extra_items=...) requires Python 3.15+")

    from typing import NotRequired, TypedDict

    class TaggedRecord(TypedDict, extra_items=str):
        id: int

    class FlexibleRecord(TypedDict, extra_items=int | str):
        id: int
        label: NotRequired[str]

    class NestedExtraRecord(TypedDict, extra_items=list[int]):
        name: str

    @type_enforced.Enforcer
    def accept_tagged(rec: TaggedRecord) -> TaggedRecord:
        return rec

    @type_enforced.Enforcer
    def accept_tagged_list(recs: list[TaggedRecord]) -> list[TaggedRecord]:
        return recs

    @type_enforced.Enforcer
    def accept_flexible(rec: FlexibleRecord) -> FlexibleRecord:
        return rec

    @type_enforced.Enforcer
    def accept_nested_extra(rec: NestedExtraRecord) -> NestedExtraRecord:
        return rec

    assert accept_tagged({"id": 1}) == {"id": 1}
    assert accept_tagged({"id": 1, "env": "prod", "region": "us"}) == {
        "id": 1,
        "env": "prod",
        "region": "us",
    }
    assert accept_tagged_list([{"id": 1}, {"id": 2, "tag": "ok"}]) == [
        {"id": 1},
        {"id": 2, "tag": "ok"},
    ]

    with pytest.raises(TypeError):
        accept_tagged({"id": 1, "count": 42})

    with pytest.raises(TypeError):
        accept_tagged_list([{"id": 1}, {"id": 2, "bad": 99}])

    assert accept_flexible({"id": 1, "a": 10, "b": "hi"}) == {
        "id": 1,
        "a": 10,
        "b": "hi",
    }
    assert accept_flexible({"id": 1, "label": "main", "x": 5}) == {
        "id": 1,
        "label": "main",
        "x": 5,
    }

    with pytest.raises(TypeError):
        accept_flexible({"id": 1, "bad": 3.14})

    assert accept_nested_extra({"name": "a", "nums": [1, 2, 3]}) == {
        "name": "a",
        "nums": [1, 2, 3],
    }

    with pytest.raises(TypeError):
        accept_nested_extra({"name": "a", "nums": ["not_int"]})


def test_typeddict_closed_and_extra_items_non_strict(capsys):
    if sys.version_info < (3, 15):
        pytest.skip("PEP 728 TypedDict requires Python 3.15+")

    from typing import TypedDict

    class StrictClosed(TypedDict, closed=True):
        a: int

    class StrictExtra(TypedDict, extra_items=str):
        a: int

    @type_enforced.Enforcer(strict=False)
    def warn_closed(x: StrictClosed) -> None:
        return None

    @type_enforced.Enforcer(strict=False)
    def warn_extra(x: StrictExtra) -> None:
        return None

    warn_closed({"a": 1, "extra": 2})
    captured = capsys.readouterr()
    assert "TypeEnforced Warning" in captured.out
    assert "unexpected extra key 'extra'" in captured.out

    warn_extra({"a": 1, "extra": 123})
    captured = capsys.readouterr()
    assert "TypeEnforced Warning" in captured.out


def test_disjoint_base_pep800():
    if sys.version_info < (3, 15):
        pytest.skip("PEP 800 disjoint_base requires Python 3.15+")

    @type_enforced.Enforcer
    @typing.disjoint_base
    class DisjointA:
        def double(self, x: int) -> int:
            return x * 2

    @typing.disjoint_base
    @type_enforced.Enforcer
    class DisjointB:
        def greet(self, name: str) -> str:
            return f"hi {name}"

    assert DisjointA().double(3) == 6
    with pytest.raises(TypeError):
        DisjointA().double("3")

    assert DisjointB().greet("world") == "hi world"
    with pytest.raises(TypeError):
        DisjointB().greet(123)
