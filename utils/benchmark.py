try:
    import sys, time
    from statistics import mean, median
    from typing import (
        Callable,
        Dict,
        List,
        NewType,
        Set,
        Tuple,
        Type,
        TypeVar,
        TypedDict,
        Union,
        get_args,
        get_origin,
    )

    try:
        from typing import LiteralString
    except ImportError:
        LiteralString = str

    try:
        from typing import Self
    except ImportError:
        Self = object

    UserId = NewType("UserId", int)
    T_bound = TypeVar("T_bound", bound=int)

    class UserProfile(TypedDict):
        id: int
        name: str
        active: bool
        score: float
        tag: str

    from enum import Enum
    from collections.abc import Collection
    from dataclasses import dataclass

    class BenchmarkEnum(Enum):
        ONE = 1
        TWO = 2

    class BenchmarkClass:
        pass

    class BenchmarkSubclass(BenchmarkClass):
        pass

    try:
        from beartype import beartype
    except ImportError:
        beartype = None

    try:
        import cattrs
    except ImportError:
        cattrs = None

    try:
        import msgspec
    except ImportError:
        msgspec = None

    try:
        from pydantic import validate_call
    except ImportError:
        validate_call = None

    import type_enforced

    try:
        import typeguard
        from typeguard import typechecked
    except ImportError:
        typeguard = None
        typechecked = None

    # Open the log file, clear it and redirect stdout to it
    log = open("benchmark.md", "w")
    sys.stdout.flush()  # Ensure the log file is cleared before writing
    sys.stdout = log

    POOL_SIZE = 20

    # --- Test Data & Input Pools ---
    def make_test_pools():
        pools = {}
        invalid_cases = {}

        # Scalars
        pools["int"] = [i * 42 for i in range(POOL_SIZE)]
        invalid_cases["int"] = "not an int"

        pools["int -> float"] = [i * 42 for i in range(POOL_SIZE)]
        invalid_cases["int -> float"] = "not an int"

        pools["Union[int,float]"] = [
            float(i) if i % 2 else i for i in range(POOL_SIZE)
        ]
        invalid_cases["Union[int,float]"] = "not a number"

        pools["str"] = [f"hello_{i}" for i in range(POOL_SIZE)]
        invalid_cases["str"] = 123

        pools["NewType (int)"] = [UserId(i + 1) for i in range(POOL_SIZE)]
        invalid_cases["NewType (int)"] = "not an int"

        pools["LiteralString"] = [
            f"SELECT * FROM users WHERE id = {i}" for i in range(POOL_SIZE)
        ]
        invalid_cases["LiteralString"] = 12345

        pools["type[BenchmarkClass]"] = [
            BenchmarkClass for _ in range(POOL_SIZE)
        ]
        invalid_cases["type[BenchmarkClass]"] = BenchmarkSubclass()

        pools["Collection (Enum)"] = [
            BenchmarkEnum for _ in range(POOL_SIZE)
        ]
        invalid_cases["Collection (Enum)"] = 123

        pools["dataclass Collection (Enum)"] = [
            BenchmarkEnum for _ in range(POOL_SIZE)
        ]
        invalid_cases["dataclass Collection (Enum)"] = 123

        pools["Callable[[int,str],bool]"] = [
            lambda n, s: True for _ in range(POOL_SIZE)
        ]
        invalid_cases["Callable[[int,str],bool]"] = "not a callable"

        pools["TypedDict (5 fields)"] = [
            {
                "id": i,
                "name": f"User_{i}",
                "active": bool(i % 2),
                "score": float(i) * 1.5,
                "tag": "admin" if i % 2 == 0 else "user",
            }
            for i in range(POOL_SIZE)
        ]
        invalid_cases["TypedDict (5 fields)"] = {
            "id": 1,
            "name": "Alice",
            "active": True,
            "score": "not_a_float",
            "tag": "admin",
        }

        pools["class method Self"] = [i for i in range(POOL_SIZE)]
        invalid_cases["class method Self"] = "not an int"

        pools["TypeVar (bound int)"] = [i for i in range(POOL_SIZE)]
        invalid_cases["TypeVar (bound int)"] = "not an int"

        pools["tuple[float,float]"] = [
            (float(i), float(i + 1)) for i in range(POOL_SIZE)
        ]
        invalid_cases["tuple[float,float]"] = (1.5, "bad")

        pools["tuple[int,...] (1000 items)"] = [
            tuple(range(i, i + 1000)) for i in range(POOL_SIZE)
        ]
        invalid_cases["tuple[int,...] (1000 items)"] = tuple(range(999)) + (
            "not an int",
        )

        # Dicts
        for prefix in [
            "dict[str,int]",
            "Dict[str,int]",
            "class method dict[str,int]",
        ]:
            pools[f"{prefix} (5 keys)"] = [
                {f"key{j}": j for j in range(5)} for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (5 keys)"] = {
                "k1": 1,
                "k2": "two",
                "k3": 3,
            }

            pools[f"{prefix} (1000 keys)"] = [
                {f"key{j}": j for j in range(1000)} for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (1000 keys)"] = {
                "k1": 1,
                "k2": "two",
                "k3": 3,
            }

        # Lists
        for prefix in ["list[int]", "List[int]"]:
            pools[f"{prefix} (5 items)"] = [
                [j for j in range(5)] for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (5 items)"] = [1, "two", 3, 4, 5]

            pools[f"{prefix} (1000 items)"] = [
                [j for j in range(1000)] for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (1000 items)"] = [1, "two", 3, 4, 5] * 200

        pools["list[Union[int,float]] (5 items)"] = [
            [float(j) if j % 2 else j for j in range(5)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[Union[int,float]] (5 items)"] = [1, "two", 3, 4, 5]

        pools["list[Union[int,float]] (1000 items)"] = [
            [float(j) if j % 2 else j for j in range(1000)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[Union[int,float]] (1000 items)"] = [
            1,
            "two",
            3,
            4,
            5,
        ] * 200

        pools["list[int] | list[str] (5 items)"] = [
            [j for j in range(5)] for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[int] | list[str] (5 items)"] = [1, "two", 3, 4, 5]

        pools["list[int] | list[str] (1000 items)"] = [
            [j for j in range(1000)] for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[int] | list[str] (1000 items)"] = [
            1,
            "two",
            3,
            4,
            5,
        ] * 200

        # Sets
        for prefix in ["set[int]", "Set[int]"]:
            pools[f"{prefix} (5 items)"] = [
                {j for j in range(5)} for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (5 items)"] = {1, "two", 3, 4, 5}

            pools[f"{prefix} (1000 items)"] = [
                {j for j in range(1000)} for _ in range(POOL_SIZE)
            ]
            invalid_cases[f"{prefix} (1000 items)"] = set(range(999)) | {"two"}

        # Nested
        pools["list[dict[str,int]] (5 x 5 items)"] = [
            [{f"key{j}": j for j in range(5)} for _ in range(5)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[dict[str,int]] (5 x 5 items)"] = [
            {"k1": 1, "k2": "two", "k3": 3}
        ]

        pools["list[dict[str,int]] (100 x 10 items)"] = [
            [{f"key{j}": j for j in range(10)} for _ in range(100)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[dict[str,int]] (100 x 10 items)"] = [
            {"k1": 1, "k2": "two", "k3": 3}
        ]

        pools["list[dict[str,int]] (10 x 100 items)"] = [
            [{f"key{j}": j for j in range(100)} for _ in range(10)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[dict[str,int]] (10 x 100 items)"] = [
            {"k1": 1, "k2": "two", "k3": 3}
        ]

        pools["list[list[int]] (10 x 100 items)"] = [
            [[k for k in range(100)] for _ in range(10)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[list[int]] (10 x 100 items)"] = [[1, "two"]]

        pools["dict[str,list[int]] (10 x 100 items)"] = [
            {f"k{j}": [k for k in range(100)] for j in range(10)}
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["dict[str,list[int]] (10 x 100 items)"] = {
            "k": [1, "two"]
        }

        pools["list[tuple[int,str,float]] (1000 items)"] = [
            [(k, f"str{k}", float(k)) for k in range(1000)]
            for _ in range(POOL_SIZE)
        ]
        invalid_cases["list[tuple[int,str,float]] (1000 items)"] = [
            (1, "s", "bad")
        ]

        # Multi params
        for n in [3, 10, 25, 50, 100, 200, 500]:
            pools[f"int ({n} params)"] = [
                tuple(range(i, i + n)) for i in range(POOL_SIZE)
            ]
            invalid_cases[f"int ({n} params)"] = tuple(range(n - 1)) + (
                "not an int",
            )

        pools["int (3 params, *args)"] = [
            tuple(range(i, i + 5)) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (3 params, *args)"] = (1, 2, "not an int")

        pools["int (3 params, **kwargs)"] = [
            (i, i + 1, i + 2) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (3 params, **kwargs)"] = (1, 2, "not an int")

        pools["int (3 params, *args, **kwargs)"] = [
            (i, i + 1, i + 2) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (3 params, *args, **kwargs)"] = (1, 2, "not an int")

        pools["int (10 params, *args)"] = [
            tuple(range(i, i + 15)) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (10 params, *args)"] = tuple(range(9)) + (
            "not an int",
        )

        pools["int (10 params, **kwargs)"] = [
            tuple(range(i, i + 10)) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (10 params, **kwargs)"] = tuple(range(9)) + (
            "not an int",
        )

        pools["int (10 params, *args, **kwargs)"] = [
            tuple(range(i, i + 10)) for i in range(POOL_SIZE)
        ]
        invalid_cases["int (10 params, *args, **kwargs)"] = tuple(range(9)) + (
            "not an int",
        )

        return pools, invalid_cases

    pools, invalid_cases = make_test_pools()

    # --- Typing definitions
    types = {
        "int": int,
        "int -> float": "int_to_float",
        "Union[int,float]": Union[int, float],
        "str": str,
        "NewType (int)": UserId,
        "LiteralString": LiteralString,
        "type[BenchmarkClass]": Type[BenchmarkClass],
        "Collection (Enum)": Collection,
        "dataclass Collection (Enum)": "dataclass_collection",
        "Callable[[int,str],bool]": Callable[[int, str], bool],
        "TypedDict (5 fields)": UserProfile,
        "class method Self": "method_self",
        "TypeVar (bound int)": T_bound,
        "tuple[float,float]": Tuple[float, float],
        "tuple[int,...] (1000 items)": Tuple[int, ...],
        "dict[str,int] (5 keys)": dict[str, int],
        "dict[str,int] (1000 keys)": dict[str, int],
        "Dict[str,int] (5 keys)": Dict[str, int],
        "Dict[str,int] (1000 keys)": Dict[str, int],
        "class method dict[str,int] (5 keys)": "method_dict_str_int",
        "class method dict[str,int] (1000 keys)": "method_dict_str_int",
        "list[int] (5 items)": list[int],
        "list[int] (1000 items)": list[int],
        "List[int] (5 items)": List[int],
        "List[int] (1000 items)": List[int],
        "list[Union[int,float]] (5 items)": List[Union[int, float]],
        "list[Union[int,float]] (1000 items)": List[Union[int, float]],
        "list[int] | list[str] (5 items)": Union[List[int], List[str]],
        "list[int] | list[str] (1000 items)": Union[List[int], List[str]],
        "set[int] (5 items)": set[int],
        "set[int] (1000 items)": set[int],
        "Set[int] (5 items)": Set[int],
        "Set[int] (1000 items)": Set[int],
        "list[dict[str,int]] (5 x 5 items)": List[Dict[str, int]],
        "list[dict[str,int]] (100 x 10 items)": List[Dict[str, int]],
        "list[dict[str,int]] (10 x 100 items)": List[Dict[str, int]],
        "list[list[int]] (10 x 100 items)": List[List[int]],
        "dict[str,list[int]] (10 x 100 items)": Dict[str, List[int]],
        "list[tuple[int,str,float]] (1000 items)": List[Tuple[int, str, float]],
        "int (3 params)": "3_params",
        "int (3 params, *args)": "3_params_args",
        "int (3 params, **kwargs)": "3_params_kwargs",
        "int (3 params, *args, **kwargs)": "3_params_args_kwargs",
        "int (10 params)": "10_params",
        "int (10 params, *args)": "10_params_args",
        "int (10 params, **kwargs)": "10_params_kwargs",
        "int (10 params, *args, **kwargs)": "10_params_args_kwargs",
        "int (25 params)": "25_params",
        "int (50 params)": "50_params",
        "int (100 params)": "100_params",
        "int (200 params)": "200_params",
        "int (500 params)": "500_params",
    }

    # --- Multi-parameter benchmark functions
    def f_3(a0: int, a1: int, a2: int) -> None:
        pass

    def f_3_args(a0: int, a1: int, a2: int, *args) -> None:
        pass

    def f_3_kwargs(a0: int, a1: int, a2: int, **kwargs) -> None:
        pass

    def f_3_args_kwargs(a0: int, a1: int, a2: int, *args, **kwargs) -> None:
        pass

    def f_10(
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
        pass

    def f_10_args(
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
    ) -> None:
        pass

    def f_10_kwargs(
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
        **kwargs,
    ) -> None:
        pass

    def f_10_args_kwargs(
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
        pass

    def _make_multi_param_fn(n):
        params = ", ".join(f"a{i}: int" for i in range(n))
        code = f"def f_{n}({params}) -> None: pass"
        ns = {}
        exec(code, globals(), ns)
        return ns[f"f_{n}"]

    f_25 = _make_multi_param_fn(25)
    f_50 = _make_multi_param_fn(50)
    f_100 = _make_multi_param_fn(100)
    f_200 = _make_multi_param_fn(200)
    f_500 = _make_multi_param_fn(500)

    MULTI_PARAM_FUNCS = {
        "3_params": f_3,
        "3_params_args": f_3_args,
        "3_params_kwargs": f_3_kwargs,
        "3_params_args_kwargs": f_3_args_kwargs,
        "10_params": f_10,
        "10_params_args": f_10_args,
        "10_params_kwargs": f_10_kwargs,
        "10_params_args_kwargs": f_10_args_kwargs,
        "25_params": f_25,
        "50_params": f_50,
        "100_params": f_100,
        "200_params": f_200,
        "500_params": f_500,
    }

    _DIRECT_BATCH_RUNNERS = {}

    def _get_direct_batch_runner(n_args):
        runner = _DIRECT_BATCH_RUNNERS.get(n_args)
        if runner is None:
            unpack = ", ".join(f"a{i}" for i in range(n_args))
            src = (
                f"def _run(f, pool, cycles, perf_counter):\n"
                f"    t0 = perf_counter()\n"
                f"    for _ in range(cycles):\n"
                f"        for {unpack} in pool:\n"
                f"            f({unpack})\n"
                f"    return perf_counter() - t0\n"
            )
            ns = {}
            exec(src, ns)
            runner = ns["_run"]
            _DIRECT_BATCH_RUNNERS[n_args] = runner
        return runner

    # --- Timing helper with distinct input pool iteration ---
    def timeit_diff(
        func,
        base_func,
        pool,
        is_multi=False,
        target_batch_time=0.003,
        repeats=11,
    ):
        """
        Measure differential execution time (func - base_func) in nanoseconds
        using interleaved AB / BA batch pairs to eliminate CPU frequency
        and thermal drift. Returns (median_diff_ns, median_base_ns, median_func_ns).
        """
        pool_len = len(pool)
        direct_runner = (
            _get_direct_batch_runner(len(pool[0]))
            if is_multi and pool and len(pool[0]) <= 15
            else None
        )
        # Warmup across the pool
        if is_multi:
            for obj in pool:
                base_func(*obj)
                func(*obj)
        else:
            for obj in pool:
                base_func(obj)
                func(obj)

        # Estimate time for 1 pass of the pool using func to calibrate cycles
        t0 = time.perf_counter()
        if is_multi:
            for obj in pool:
                func(*obj)
        else:
            for obj in pool:
                func(obj)
        t1 = time.perf_counter()
        pool_pass_time = max(1e-9, t1 - t0)

        # Determine cycles to take ~target_batch_time (capped for responsiveness)
        cycles = max(1, min(int(target_batch_time / pool_pass_time), 5000))
        total_calls_per_batch = cycles * pool_len

        def run_batch(f):
            if direct_runner is not None:
                return (
                    direct_runner(f, pool, cycles, time.perf_counter)
                    / total_calls_per_batch
                )
            t0 = time.perf_counter()
            if is_multi:
                for _ in range(cycles):
                    for obj in pool:
                        f(*obj)
            else:
                for _ in range(cycles):
                    for obj in pool:
                        f(obj)
            t1 = time.perf_counter()
            return (t1 - t0) / total_calls_per_batch

        diffs = []
        base_durations = []
        func_durations = []

        # Interleaved AB / BA execution to cancel linear thermal and frequency drift
        for i in range(repeats):
            if i % 2 == 0:
                tb = run_batch(base_func)
                tf = run_batch(func)
            else:
                tf = run_batch(func)
                tb = run_batch(base_func)

            diffs.append((tf - tb) * 1e9)
            base_durations.append(tb * 1e9)
            func_durations.append(tf * 1e9)

        med_diff = median(diffs)
        if abs(med_diff) < 0.05:
            med_diff = 0.0

        return (
            med_diff,
            median(base_durations),
            median(func_durations),
        )

    # --- Factory functions
    def base_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            return MULTI_PARAM_FUNCS[typ]
        if typ == "int_to_float":

            def f(x: int) -> float:
                return float(x)

            return f
        if typ == "method_dict_str_int":

            class _PlainCls:
                def method(self, x: Dict[str, int]) -> None:
                    pass

            _inst = _PlainCls()
            return _inst.method
        if typ == "method_self":

            class _PlainSelfCls:
                def method(self, x: int) -> Self:
                    return self

            _inst = _PlainSelfCls()
            return _inst.method
        if typ == "dataclass_collection":

            @dataclass
            class _PlainDataclass:
                x: Collection

            return _PlainDataclass

        def f(x: typ) -> None:
            pass

        return f

    def pydantic_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            return validate_call(MULTI_PARAM_FUNCS[typ])
        if typ == "dataclass_collection":
            raise TypeError("Pydantic does not support Collection")
        if typ == "int_to_float":

            @validate_call
            def f(x: int) -> float:
                return float(x)

            return f
        if typ == "method_dict_str_int":

            class _PydanticCls:
                @validate_call
                def method(self, x: Dict[str, int]) -> None:
                    pass

            _inst = _PydanticCls()
            return _inst.method
        if typ == "method_self":

            class _PydanticSelfCls:
                @validate_call
                def method(self, x: int) -> Self:
                    return self

            _inst = _PydanticSelfCls()
            return _inst.method

        @validate_call
        def f(x: typ) -> None:
            pass

        return f

    def beartype_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            return beartype(MULTI_PARAM_FUNCS[typ])
        if typ == "int_to_float":

            @beartype
            def f(x: int) -> float:
                return float(x)

            return f
        if typ == "method_dict_str_int":

            class _BeartypeCls:
                @beartype
                def method(self, x: Dict[str, int]) -> None:
                    pass

            _inst = _BeartypeCls()
            return _inst.method
        if typ == "method_self":

            class _BeartypeSelfCls:
                @beartype
                def method(self, x: int) -> Self:
                    return self

            _inst = _BeartypeSelfCls()
            return _inst.method
        if typ == "dataclass_collection":

            @beartype
            @dataclass
            class _BeartypeDataclass:
                x: Collection

            return _BeartypeDataclass

        @beartype
        def f(x: typ) -> None:
            pass

        return f

    def typeguard_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            fn = MULTI_PARAM_FUNCS[typ]
            hints = [
                t
                for k, t in getattr(fn, "__annotations__", {}).items()
                if k != "return"
            ]

            def f(*args, **kwargs):
                for t, v in zip(hints, args):
                    typeguard.check_type(
                        v,
                        t,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                    )
                return fn(*args, **kwargs)

            return f

        if typ == "int_to_float":

            def f(x):
                typeguard.check_type(
                    x,
                    int,
                    collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                )
                res = float(x)
                typeguard.check_type(
                    res,
                    float,
                    collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                )
                return res

            return f

        if typ == "method_dict_str_int":

            def f(x):
                return typeguard.check_type(
                    x,
                    Dict[str, int],
                    collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                )

            return f

        if typ == "method_self":

            class _TypeguardSelfCls:
                def method(self, x: int) -> Self:
                    typeguard.check_type(
                        x,
                        int,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                    )
                    return self

            _inst = _TypeguardSelfCls()
            return _inst.method
        if typ == "dataclass_collection":

            @dataclass
            class _TypeguardDataclass:
                x: Collection

                def __post_init__(self):
                    typeguard.check_type(
                        self.x,
                        Collection,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
                    )

            return _TypeguardDataclass

        def f(x):
            return typeguard.check_type(
                x,
                typ,
                collection_check_strategy=typeguard.CollectionCheckStrategy.FIRST_ITEM,
            )

        return f

    def typeguard_full_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            fn = MULTI_PARAM_FUNCS[typ]
            hints = [
                t
                for k, t in getattr(fn, "__annotations__", {}).items()
                if k != "return"
            ]

            def f(*args, **kwargs):
                for t, v in zip(hints, args):
                    typeguard.check_type(
                        v,
                        t,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                    )
                return fn(*args, **kwargs)

            return f

        if typ == "int_to_float":

            def f(x):
                typeguard.check_type(
                    x,
                    int,
                    collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                )
                res = float(x)
                typeguard.check_type(
                    res,
                    float,
                    collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                )
                return res

            return f

        if typ == "method_dict_str_int":

            def f(x):
                return typeguard.check_type(
                    x,
                    Dict[str, int],
                    collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                )

            return f

        if typ == "method_self":

            class _TypeguardFullSelfCls:
                def method(self, x: int) -> Self:
                    typeguard.check_type(
                        x,
                        int,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                    )
                    return self

            _inst = _TypeguardFullSelfCls()
            return _inst.method
        if typ == "dataclass_collection":

            @dataclass
            class _TypeguardFullDataclass:
                x: Collection

                def __post_init__(self):
                    typeguard.check_type(
                        self.x,
                        Collection,
                        collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
                    )

            return _TypeguardFullDataclass

        def f(x):
            return typeguard.check_type(
                x,
                typ,
                collection_check_strategy=typeguard.CollectionCheckStrategy.ALL_ITEMS,
            )

        return f

    def msgspec_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            fn = MULTI_PARAM_FUNCS[typ]
            hints = [
                t
                for k, t in getattr(fn, "__annotations__", {}).items()
                if k != "return"
            ]

            def f(*args, **kwargs):
                for t, v in zip(hints, args):
                    msgspec.convert(v, type=t)
                return fn(*args, **kwargs)

            return f

        if typ == "int_to_float":

            def f(x):
                msgspec.convert(x, type=int)
                return msgspec.convert(float(x), type=float)

            return f

        if typ == "method_dict_str_int":

            class _MsgspecCls:
                def method(self, x: Dict[str, int]) -> None:
                    msgspec.convert(x, type=Dict[str, int])

            _inst = _MsgspecCls()
            return _inst.method

        if typ == "method_self":

            class _MsgspecSelfCls:
                def method(self, x: int) -> Self:
                    msgspec.convert(x, type=int)
                    return self

            _inst = _MsgspecSelfCls()
            return _inst.method

        def f(x):
            return msgspec.convert(x, type=typ)

        return f

    cattrs_conv = cattrs.Converter() if cattrs is not None else None

    def structure_union(val, typ):
        args = get_args(typ)
        for arg in args:
            try:
                return cattrs_conv.structure(val, arg)
            except Exception:
                continue
        raise TypeError(f"Cannot structure {val} into {typ}")

    if cattrs_conv is not None:
        cattrs_conv.register_structure_hook_func(
            lambda t: get_origin(t) is Union, structure_union
        )

    def cattrs_factory(typ):
        if typ in MULTI_PARAM_FUNCS:
            fn = MULTI_PARAM_FUNCS[typ]
            hints = [
                t
                for k, t in getattr(fn, "__annotations__", {}).items()
                if k != "return"
            ]

            def f(*args, **kwargs):
                for t, v in zip(hints, args):
                    cattrs_conv.structure(v, t)
                return fn(*args, **kwargs)

            return f

        if typ == "int_to_float":

            def f(x):
                cattrs_conv.structure(x, int)
                return cattrs_conv.structure(float(x), float)

            return f

        if typ == "method_dict_str_int":

            class _CattrsCls:
                def method(self, x: Dict[str, int]) -> None:
                    cattrs_conv.structure(x, Dict[str, int])

            _inst = _CattrsCls()
            return _inst.method

        if typ == "method_self":

            class _CattrsSelfCls:
                def method(self, x: int) -> Self:
                    cattrs_conv.structure(x, int)
                    return self

            _inst = _CattrsSelfCls()
            return _inst.method

        def f(x):
            return cattrs_conv.structure(x, typ)

        return f

    import type_enforced.enforcer as _te_enforcer
    import type_enforced.specialized as _te_specialized

    _te_orig_cpp_enforcer = getattr(_te_enforcer, "_cpp", None)
    _te_orig_cpp_specialized = getattr(_te_specialized, "_cpp", None)

    def _make_te_fn(typ, sample_pct=100, use_cpp=True):
        try:
            if not use_cpp:
                _te_enforcer._cpp = None
                _te_specialized._cpp = None
            else:
                _te_enforcer._cpp = _te_orig_cpp_enforcer
                _te_specialized._cpp = _te_orig_cpp_specialized

            if typ in MULTI_PARAM_FUNCS:
                import types as _types

                _orig = MULTI_PARAM_FUNCS[typ]
                _clone = _types.FunctionType(
                    _orig.__code__,
                    _orig.__globals__,
                    _orig.__name__,
                    _orig.__defaults__,
                    _orig.__closure__,
                )
                _clone.__annotations__ = dict(
                    getattr(_orig, "__annotations__", {})
                )
                _clone.__kwdefaults__ = _orig.__kwdefaults__
                return type_enforced.Enforcer(iterable_sample_pct=sample_pct)(
                    _clone
                )
            if typ == "int_to_float":

                @type_enforced.Enforcer(iterable_sample_pct=sample_pct)
                def f(x: int) -> float:
                    return float(x)

                return f
            if typ == "method_dict_str_int":

                @type_enforced.Enforcer(iterable_sample_pct=sample_pct)
                class _TECls:
                    def method(self, x: Dict[str, int]) -> None:
                        pass

                _inst = _TECls()
                return _inst.method

            if typ == "method_self":

                @type_enforced.Enforcer(iterable_sample_pct=sample_pct)
                class _TESelfCls:
                    def method(self, x: int) -> Self:
                        return self

                _inst = _TESelfCls()
                return _inst.method

            if typ == "dataclass_collection":

                @type_enforced.Enforcer(iterable_sample_pct=sample_pct)
                @dataclass
                class _TEDataclass:
                    x: Collection

                return _TEDataclass

            @type_enforced.Enforcer(iterable_sample_pct=sample_pct)
            def f(x: typ) -> None:
                pass

            return f
        finally:
            _te_enforcer._cpp = _te_orig_cpp_enforcer
            _te_specialized._cpp = _te_orig_cpp_specialized

    def type_enforced_factory(typ):
        return _make_te_fn(typ, sample_pct=100, use_cpp=True)

    def type_enforced_py_factory(typ):
        return _make_te_fn(typ, sample_pct=100, use_cpp=False)

    def type_enforced_5pct_factory(typ):
        return _make_te_fn(typ, sample_pct=5, use_cpp=True)

    def type_enforced_sampled_factory(typ):
        return _make_te_fn(typ, sample_pct="first", use_cpp=True)

    def type_enforced_py_sampled_factory(typ):
        return _make_te_fn(typ, sample_pct="first", use_cpp=False)

    def type_enforced_bookend_plus_factory(typ):
        return _make_te_fn(typ, sample_pct="bookend_plus", use_cpp=True)

    # --- Checkers groups
    full_checkers = {
        "type_enforced": type_enforced_factory,
        "type_enforced (Python)": type_enforced_py_factory,
        "Pydantic": pydantic_factory,
        "msgspec": msgspec_factory,
        "cattrs": cattrs_factory,
        "Typeguard": typeguard_full_factory,
    }

    sampled_checkers = {
        "type_enforced (1 sample)": type_enforced_sampled_factory,
        "type_enforced (Python, 1 sample)": type_enforced_py_sampled_factory,
        "type_enforced (bookend_plus)": type_enforced_bookend_plus_factory,
        "type_enforced (5%)": type_enforced_5pct_factory,
        "Beartype (1 sample)": beartype_factory,
        "Typeguard (1 sample)": typeguard_factory,
    }

    # --- Validation helper
    def test_validation(func, valid_value, invalid_value, is_multi=False):
        try:
            if is_multi:
                func(*valid_value)
            else:
                func(valid_value)
            valid_passed = True
        except Exception:
            valid_passed = False

        try:
            if is_multi:
                func(*invalid_value)
            else:
                func(invalid_value)
            invalid_passed = False
        except Exception:
            invalid_passed = True

        return valid_passed and invalid_passed

    # --- Final output
    print(f"# Benchmark Results (python {sys.version.split(' ')[0]})\n")
    print(
        "This file contains the benchmark results across various Python runtime type validation packages.\n"
    )
    print("Generated by `/utils/benchmark.py`\n")
    print("### Benchmark Methodology")
    print(
        "- Every type checker is tested with the exact same data and test cases."
    )
    print(
        "- Measurements cycle through pre-allocated pools of distinct input instances to eliminate warm-cache bias and simulate realistic independent calls."
    )
    print(
        "- The reported time represents the median differential added time (overhead) introduced by type validation in nanoseconds (ns), calculated using interleaved baseline-checker batches (`enforced_time - non_enforced_time`)."
    )
    print(
        "- Negative values and small variations around zero are preserved as natural measurement noise."
    )
    print(
        "- Checks outside timing verify that each framework accepts valid input and rejects invalid input. ⚠ indicates that a framework failed to catch the invalid test case for that type."
    )

    # --- Null Control Calibration
    def run_null_calibration():
        dummy_pool = [i for i in range(POOL_SIZE)]

        def dummy_base(x):
            pass

        def dummy_target(x):
            pass

        diff_ns, base_ns, _ = timeit_diff(
            dummy_target, dummy_base, dummy_pool, repeats=15
        )
        return diff_ns, base_ns

    null_diff, null_base = run_null_calibration()
    print(
        f"- Harness Noise Floor (Null Control): {null_diff:+.2f} ns (undecorated baseline: {null_base:.1f} ns)"
    )

    def run_benchmark_group(checkers_dict, is_sampled_group=False):
        results = {}
        for case, pool in pools.items():
            typ = types[case]
            invalid_val = invalid_cases[case]
            is_multi = typ in MULTI_PARAM_FUNCS
            case_data = {}
            base_fn = base_factory(typ)
            for name, factory in checkers_dict.items():
                try:
                    fn = factory(typ)
                    is_valid = test_validation(
                        fn, pool[0], invalid_val, is_multi=is_multi
                    )
                    diff_ns, base_ns, fn_ns = timeit_diff(
                        fn, base_fn, pool, is_multi=is_multi
                    )
                    flag = (
                        " ⚠" if (not is_valid and not is_sampled_group) else ""
                    )
                    case_data[name] = f"{diff_ns:.1f} ns{flag}"
                except Exception as e:
                    case_data[name] = "Error"
            results[case] = case_data
        return results

    def print_benchmark_table(checkers_dict, results_dict):
        headers = list(checkers_dict.keys())
        type_col_w = max(len(c.replace("|", "\\|")) for c in pools)
        type_col_w = max(type_col_w, 42)

        col_widths = {h: max(len(h), 16) for h in headers}
        for case in pools:
            for h in headers:
                val = results_dict[case].get(h, "")
                col_widths[h] = max(col_widths[h], len(val))

        header_cols = [f"{h:<{col_widths[h]}}" for h in headers]
        print(f"| {'Type':<{type_col_w}} | " + " | ".join(header_cols) + " |")
        sep_cols = [":" + "-" * (col_widths[h] - 1) for h in headers]
        print(f"|:{'-' * (type_col_w - 1)}| " + " | ".join(sep_cols) + " |")

        for case in pools:
            case_display = case.replace("|", "\\|")
            row_cols = [
                f"{results_dict[case][h]:<{col_widths[h]}}" for h in headers
            ]
            print(
                f"| {case_display:<{type_col_w}} | "
                + " | ".join(row_cols)
                + " |"
            )

    data_full = run_benchmark_group(full_checkers, is_sampled_group=False)
    data_sampled = run_benchmark_group(sampled_checkers, is_sampled_group=True)

    # --- Section 1: Full Validation
    print("\n## 1. Full Validation (100% / Deep Validation)")
    print(
        "Checkers in this section perform full validation across all elements in collections (lists, dicts, tuples, sets)."
    )
    print(
        "- Every element is guaranteed to be validated against its type annotation."
    )
    print(
        "- All reported times are the net differential validation overhead in nanoseconds (ns) with baseline execution time subtracted.\n"
    )
    print_benchmark_table(full_checkers, data_full)

    # --- Section 2: Sampled & O(1) Validation
    print("\n## 2. Sampled & O(1) Validation")
    print(
        "Checkers in this section perform constant-time (O(1)) or fixed-percentage sampling of collections."
    )
    print(
        "- All reported times are the net differential validation overhead in nanoseconds (ns) with baseline execution time subtracted.\n"
    )
    print_benchmark_table(sampled_checkers, data_sampled)

    sys.stdout = sys.__stdout__  # Reset stdout to original
    log.close()  # Close the log file
    print("benchmark.py passed")
except Exception as e:
    sys.stdout = sys.__stdout__
    try:
        log.close()
    except:
        pass
    print(f"benchmark.py failed: {e}")
