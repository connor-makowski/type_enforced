import abc
import ast
import inspect
import textwrap
import types
import warnings
from itertools import islice
from typing import Type

from type_enforced.utils import has_cpp

if has_cpp():
    try:
        from type_enforced import cpp as _cpp

        if not hasattr(_cpp, "create_validator"):
            _cpp = None
    except ImportError:
        _cpp = None
else:
    _cpp = None

_CODE_CACHE = {}


def _fast_fix_locations(root, lineno=1, col_offset=0):
    stack = [root]
    while stack:
        node = stack.pop()
        node.lineno = lineno
        node.col_offset = col_offset
        node.end_lineno = lineno
        node.end_col_offset = col_offset
        for field in node._fields:
            v = getattr(node, field, None)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, ast.AST):
                        stack.append(item)
            elif isinstance(v, ast.AST):
                stack.append(v)


def _freeze_exp(exp):
    if exp is None:
        return None
    if isinstance(exp, dict):
        items = []
        for k, v in exp.items():
            if isinstance(k, tuple):
                k_frozen = tuple(_freeze_exp(sub) for sub in k)
            else:
                k_frozen = k
            items.append((k_frozen, _freeze_exp(v)))
        return tuple(items)
    if isinstance(exp, (tuple, list, set, frozenset)):
        return tuple(_freeze_exp(item) for item in exp)
    return exp


_WEYL_STATE = 0


def _fast_quasi_rand(bound):
    global _WEYL_STATE
    _WEYL_STATE = (_WEYL_STATE + 0x9E3779B9) & 0xFFFFFFFF
    return (_WEYL_STATE * bound) >> 32


def _choice(seq):
    return seq[_fast_quasi_rand(len(seq))]


def _random_set_item(s):
    return next(iter(s))


def _log_count(length):
    if length <= 0:
        return 0
    return max(1, (length - 1).bit_length())


def create_specialized_class(base_cls, fn_qualname, call_method):
    """
    Dynamically creates a subclass of base_cls with __slots__ = () and the given __call__ method.
    """
    clean_name = fn_qualname.replace(".", "_").replace("<", "").replace(">", "")
    return type(
        f"Specialized_{clean_name}",
        (base_cls,),
        {
            "__slots__": (),
            "__call__": call_method,
        },
    )


def is_simple_type(exp):
    """
    Returns True if exp is a scalar or union of scalar types (e.g. {int: None, str: None}).
    """
    return (
        isinstance(exp, dict)
        and "__extra__" not in exp
        and all(v is None for v in exp.values())
        and all(
            isinstance(k, type)
            and getattr(k, "__name__", "")
            not in ("__SelfType__", "__NeverType__")
            and getattr(k, "__origin__", None) not in (type, Type)
            for k in exp.keys()
        )
    )


def is_self_type(exp):
    return (
        isinstance(exp, dict)
        and "__extra__" not in exp
        and len(exp) == 1
        and any(
            getattr(k, "__name__", "") == "__SelfType__" for k in exp.keys()
        )
    )


_CALLABLE_BUILTIN_TYPES = frozenset(
    {
        staticmethod,
        classmethod,
        types.FunctionType,
        types.BuiltinFunctionType,
        types.MethodType,
        types.BuiltinMethodType,
        types.GeneratorType,
    }
)


def is_callable_type(exp):
    if (
        not isinstance(exp, dict)
        or "__extra__" not in exp
        or not isinstance(exp["__extra__"], dict)
        or len(exp["__extra__"]) != 1
        or exp["__extra__"].get("__callable__") is not True
    ):
        return False
    for k, v in exp.items():
        if k == "__extra__":
            continue
        if v is not None:
            return False
        if (
            k not in _CALLABLE_BUILTIN_TYPES
            and getattr(k, "__name__", "") != "FunctionMethodEnforcer"
        ):
            return False
    return True


def is_uninitialized_class_type(exp):
    return (
        isinstance(exp, dict)
        and "__extra__" not in exp
        and bool(exp)
        and all(v is None for v in exp.values())
        and all(
            getattr(k, "__origin__", None) in (type, Type) or k in (type, Type)
            for k in exp.keys()
        )
    )


def is_typeddict_type(exp):
    return (
        isinstance(exp, dict)
        and len(exp) == 2
        and "__extra__" in exp
        and isinstance(exp["__extra__"], dict)
        and len(exp["__extra__"]) == 1
        and "__typeddict__" in exp["__extra__"]
        and dict in exp
        and exp[dict] is None
    )


def can_specialize_type(exp):
    """
    Recursively determines if an expected type expression can be specialized via AST.
    Supports scalars, unions, lists, dicts, sets, tuples, Callables, Type[T],
    TypedDict, and Self to arbitrary nesting depths, including multi-variant collection schemas.
    """
    if (
        exp is None
        or is_simple_type(exp)
        or is_self_type(exp)
        or is_callable_type(exp)
        or is_uninitialized_class_type(exp)
    ):
        return True
    if is_typeddict_type(exp):
        td_info = exp["__extra__"]["__typeddict__"]
        extra_items = td_info.get("extra_items")
        if extra_items is not None and not can_specialize_type(extra_items):
            return False
        return all(can_specialize_type(fe) for fe in td_info["fields"].values())
    if not isinstance(exp, dict) or len(exp) != 1 or "__extra__" in exp:
        return False
    k = next(iter(exp))
    v = exp[k]
    if k in (list, set):
        if isinstance(v, list):
            return all(can_specialize_type(variant) for variant in v)
        return can_specialize_type(v)
    if k is dict:
        if isinstance(v, list):
            return all(
                isinstance(variant, tuple)
                and len(variant) == 2
                and can_specialize_type(variant[0])
                and can_specialize_type(variant[1])
                for variant in v
            )
        return (
            isinstance(v, tuple)
            and len(v) == 2
            and can_specialize_type(v[0])
            and can_specialize_type(v[1])
        )
    if k is tuple:
        if isinstance(v, list):
            return all(
                isinstance(variant, tuple)
                and len(variant) == 2
                and (
                    can_specialize_type(variant[0])
                    if variant[1] is True
                    else (
                        isinstance(variant[0], tuple)
                        and all(
                            can_specialize_type(item) for item in variant[0]
                        )
                    )
                )
                for variant in v
            )
        if isinstance(v, tuple) and len(v) == 2:
            if v[1] is True:
                return can_specialize_type(v[0])
            elif v[1] is False and isinstance(v[0], tuple):
                return all(can_specialize_type(item) for item in v[0])
    return False


def _calc_sample_count_ast(var_expr, sample_pct, prefix, fn_globals):
    """
    Generates AST expression computing sample count for any sampling mode.
    """
    if sample_pct in ("first", "last", 0):
        return ast.Constant(value=1)
    if sample_pct == "bookend":
        return ast.Constant(value=2)
    if sample_pct == "bookend_plus":
        return ast.Constant(value=3)
    if sample_pct == "log":
        fn_globals["_log_count"] = _log_count
        return ast.Call(
            func=ast.Name(id="_log_count", ctx=ast.Load()),
            args=[
                ast.Call(
                    func=ast.Name(id="len", ctx=ast.Load()),
                    args=[var_expr],
                    keywords=[],
                )
            ],
            keywords=[],
        )
    fn_globals[f"{prefix}_pct"] = sample_pct
    return ast.Call(
        func=ast.Name(id="max", ctx=ast.Load()),
        args=[
            ast.Constant(value=1),
            ast.BinOp(
                left=ast.BinOp(
                    left=ast.BinOp(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        op=ast.Mult(),
                        right=ast.Name(id=f"{prefix}_pct", ctx=ast.Load()),
                    ),
                    op=ast.Add(),
                    right=ast.Constant(value=99),
                ),
                op=ast.FloorDiv(),
                right=ast.Constant(value=100),
            ),
        ],
        keywords=[],
    )


_VARIANT_VALIDATOR_CACHE = {}
_FALLBACK_ENFORCERS = {}


def _compile_py_variant_validator(k, variant, sample_pct):
    cache_key = (k, _freeze_exp(variant), sample_pct)
    if cache_key in _VARIANT_VALIDATOR_CACHE:
        return _VARIANT_VALIDATOR_CACHE[cache_key]

    fn_globals = {
        "type": type,
        "isinstance": isinstance,
        "len": len,
        "max": max,
        "callable": callable,
        "_fast_quasi_rand": _fast_quasi_rand,
    }
    obj_expr = ast.Name(id="obj", ctx=ast.Load())
    fail_ret = ast.Return(value=ast.Constant(value=False))
    check_stmts = generate_type_check_ast(
        obj_expr,
        {k: variant},
        fail_ret,
        fn_globals,
        "_val",
        sample_pct,
    )
    body = list(check_stmts)
    body.append(ast.Return(value=ast.Constant(value=True)))

    fn_def = ast.FunctionDef(
        name="_check_variant",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg="obj")],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=body,
        decorator_list=[],
    )
    module = ast.Module(body=[fn_def], type_ignores=[])
    _fast_fix_locations(module)
    code_mod = compile(module, "<type_enforced_variant_validator>", "exec")
    func_code = [
        c
        for c in code_mod.co_consts
        if isinstance(c, types.CodeType) and c.co_name == "_check_variant"
    ][0]
    validator_fn = types.FunctionType(
        func_code, fn_globals, name="_check_variant"
    )
    _VARIANT_VALIDATOR_CACHE[cache_key] = validator_fn
    return validator_fn


def _generate_variant_test_ast(
    var_expr, k, variant, sample_pct, prefix, fn_globals
):
    """
    Generates a boolean AST expression evaluating whether var_expr matches variant schema.
    """
    if _cpp is not None:
        try:
            cpp_val = _cpp.create_validator({k: variant}, sample_pct)
            if cpp_val is not None:
                fn_name = f"_cpp_val_{prefix}"
                fn_globals[fn_name] = cpp_val
                return ast.Call(
                    func=ast.Name(id=fn_name, ctx=ast.Load()),
                    args=[var_expr],
                    keywords=[],
                )
        except Exception:
            pass

    try:
        val_fn = _compile_py_variant_validator(k, variant, sample_pct)
        fn_name = f"_py_val_var_{prefix}"
        fn_globals[fn_name] = val_fn
        return ast.Call(
            func=ast.Name(id=fn_name, ctx=ast.Load()),
            args=[var_expr],
            keywords=[],
        )
    except Exception:
        fn_name = f"_py_val_var_{prefix}"
        fn_globals[fn_name] = (
            lambda obj, o_type=k, var=variant: _validate_variant_fallback(
                obj, o_type, var, sample_pct
            )
        )
        return ast.Call(
            func=ast.Name(id=fn_name, ctx=ast.Load()),
            args=[var_expr],
            keywords=[],
        )


def _validate_variant_fallback(obj, obj_type, variant, sample_pct):
    from .enforcer import FunctionMethodEnforcer

    enf = _FALLBACK_ENFORCERS.get(sample_pct)
    if enf is None:
        enf = FunctionMethodEnforcer(
            lambda: None, __iterable_sample_pct__=sample_pct
        )
        _FALLBACK_ENFORCERS[sample_pct] = enf
    return enf.__validate_collection_variant__(obj, obj_type, variant)


_FINAL_TYPES = frozenset({bool, type(None), range, slice, memoryview})


def _cache_abc_cls(fn, slot_sentinel, cache, cls):
    if len(cache) == 0:
        try:
            co = fn.__code__
            new_consts = tuple(
                cls if c is slot_sentinel else c for c in co.co_consts
            )
            fn.__code__ = co.replace(co_consts=new_consts)
        except Exception:
            pass
    if len(cache) < 64:
        cache.add(cls)


def _make_scalar_check_ast(
    var_expr,
    types_tuple,
    fail_call,
    ns,
    prefix,
    is_loop=False,
    isinstance_name="isinstance",
    type_name="type",
    len_name="len",
    inline_fn=None,
):
    var_class = ast.Attribute(value=var_expr, attr="__class__", ctx=ast.Load())
    if (
        len(types_tuple) == 1
        and not is_loop
        and type(types_tuple[0]) is abc.ABCMeta
    ):
        cache_name = f"{prefix}_abc_cache"
        t0_name = f"{prefix}_t0"
        ns[cache_name] = set()
        ns[t0_name] = types_tuple[0]
        if inline_fn is not None:
            slot_name = f"{prefix}_abc_slot"
            fn_name = f"{prefix}_abc_fn"
            helper_name = f"{prefix}_abc_helper"
            slot_sentinel = object()
            ns[slot_name] = slot_sentinel
            ns[fn_name] = inline_fn
            ns[helper_name] = _cache_abc_cls
            guard_test = ast.BoolOp(
                op=ast.And(),
                values=[
                    ast.Compare(
                        left=var_class,
                        ops=[ast.IsNot()],
                        comparators=[ast.Name(id=slot_name, ctx=ast.Load())],
                    ),
                    ast.Compare(
                        left=var_class,
                        ops=[ast.NotIn()],
                        comparators=[ast.Name(id=cache_name, ctx=ast.Load())],
                    ),
                ],
            )
            cache_update = [
                ast.Expr(
                    value=ast.Call(
                        func=ast.Name(id=helper_name, ctx=ast.Load()),
                        args=[
                            ast.Name(id=fn_name, ctx=ast.Load()),
                            ast.Name(id=slot_name, ctx=ast.Load()),
                            ast.Name(id=cache_name, ctx=ast.Load()),
                            var_class,
                        ],
                        keywords=[],
                    )
                )
            ]
        else:
            guard_test = ast.Compare(
                left=var_class,
                ops=[ast.NotIn()],
                comparators=[ast.Name(id=cache_name, ctx=ast.Load())],
            )
            cache_update = [
                ast.If(
                    test=ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id=len_name, ctx=ast.Load()),
                            args=[ast.Name(id=cache_name, ctx=ast.Load())],
                            keywords=[],
                        ),
                        ops=[ast.Lt()],
                        comparators=[ast.Constant(value=64)],
                    ),
                    body=[
                        ast.Expr(
                            value=ast.Call(
                                func=ast.Attribute(
                                    value=ast.Name(
                                        id=cache_name,
                                        ctx=ast.Load(),
                                    ),
                                    attr="add",
                                    ctx=ast.Load(),
                                ),
                                args=[var_class],
                                keywords=[],
                            )
                        )
                    ],
                    orelse=[],
                )
            ]
        return [
            ast.If(
                test=guard_test,
                body=[
                    ast.If(
                        test=ast.UnaryOp(
                            op=ast.Not(),
                            operand=ast.Call(
                                func=ast.Name(
                                    id=isinstance_name, ctx=ast.Load()
                                ),
                                args=[
                                    var_expr,
                                    ast.Name(id=t0_name, ctx=ast.Load()),
                                ],
                                keywords=[],
                            ),
                        ),
                        body=[fail_call],
                        orelse=cache_update,
                    )
                ],
                orelse=[],
            )
        ]
    if len(types_tuple) == 1 and types_tuple[0] in _FINAL_TYPES:
        t0_name = f"{prefix}_t0"
        ns[t0_name] = types_tuple[0]
        loc_name = f"__loc_{t0_name}" if is_loop else t0_name
        return [
            ast.If(
                test=ast.Compare(
                    left=var_class,
                    ops=[ast.IsNot()],
                    comparators=[ast.Name(id=loc_name, ctx=ast.Load())],
                ),
                body=[fail_call],
                orelse=[],
            )
        ]
    if len(types_tuple) <= 3:
        comparators = []
        for j, t in enumerate(types_tuple):
            t_name = f"{prefix}_t{j}"
            ns[t_name] = t
            loc_name = f"__loc_{t_name}" if is_loop else t_name
            comparators.append(
                ast.Compare(
                    left=var_class,
                    ops=[ast.IsNot()],
                    comparators=[ast.Name(id=loc_name, ctx=ast.Load())],
                )
            )
        if len(types_tuple) == 1:
            t0_name = f"__loc_{prefix}_t0" if is_loop else f"{prefix}_t0"
            isinst_target = ast.Name(id=t0_name, ctx=ast.Load())
        else:
            ns[f"{prefix}_types"] = types_tuple
            types_name = (
                f"__loc_{prefix}_types" if is_loop else f"{prefix}_types"
            )
            isinst_target = ast.Name(id=types_name, ctx=ast.Load())

        test = ast.BoolOp(
            op=ast.And(),
            values=comparators
            + [
                ast.UnaryOp(
                    op=ast.Not(),
                    operand=ast.Call(
                        func=ast.Name(id=isinstance_name, ctx=ast.Load()),
                        args=[var_expr, isinst_target],
                        keywords=[],
                    ),
                )
            ],
        )
        return [ast.If(test=test, body=[fail_call], orelse=[])]
    else:
        ns[f"{prefix}_types_set"] = frozenset(types_tuple)
        ns[f"{prefix}_types_tuple"] = types_tuple
        type_call = ast.Call(
            func=ast.Name(id=type_name, ctx=ast.Load()),
            args=[var_expr],
            keywords=[],
        )
        return [
            ast.If(
                test=ast.Compare(
                    left=type_call,
                    ops=[ast.NotIn()],
                    comparators=[
                        ast.Name(id=f"{prefix}_types_set", ctx=ast.Load())
                    ],
                ),
                body=[
                    ast.If(
                        test=ast.UnaryOp(
                            op=ast.Not(),
                            operand=ast.Call(
                                func=ast.Name(
                                    id=isinstance_name, ctx=ast.Load()
                                ),
                                args=[
                                    var_expr,
                                    ast.Name(
                                        id=f"{prefix}_types_tuple",
                                        ctx=ast.Load(),
                                    ),
                                ],
                                keywords=[],
                            ),
                        ),
                        body=[fail_call],
                        orelse=[],
                    )
                ],
                orelse=[],
            )
        ]


def _extract_uninit_class_info(exp):
    target_classes = []
    has_bare_type = False
    for k in exp.keys():
        if k in (type, Type):
            has_bare_type = True
        elif getattr(k, "__origin__", None) in (type, Type):
            args = getattr(k, "__args__", ())
            if args:
                target_classes.extend(args)
            else:
                has_bare_type = True
        elif isinstance(k, type):
            target_classes.append(k)
    return target_classes, has_bare_type


def _make_uninit_class_check_ast(
    var_expr,
    target_classes,
    has_bare_type,
    fail_call,
    ns,
    prefix,
    isinstance_name="isinstance",
    type_name="type",
):
    if has_bare_type or object in target_classes:
        test = ast.UnaryOp(
            op=ast.Not(),
            operand=ast.Call(
                func=ast.Name(id=isinstance_name, ctx=ast.Load()),
                args=[var_expr, ast.Name(id=type_name, ctx=ast.Load())],
                keywords=[],
            ),
        )
    elif len(target_classes) == 1:
        ns[f"{prefix}_tgt_cls"] = target_classes[0]
        test = ast.Compare(
            left=var_expr,
            ops=[ast.IsNot()],
            comparators=[ast.Name(id=f"{prefix}_tgt_cls", ctx=ast.Load())],
        )
    elif len(target_classes) <= 3:
        comparators = []
        for j, tc in enumerate(target_classes):
            ns[f"{prefix}_tgt_cls{j}"] = tc
            comparators.append(
                ast.Compare(
                    left=var_expr,
                    ops=[ast.IsNot()],
                    comparators=[
                        ast.Name(id=f"{prefix}_tgt_cls{j}", ctx=ast.Load())
                    ],
                )
            )
        test = ast.BoolOp(op=ast.And(), values=comparators)
    else:
        ns[f"{prefix}_tgt_classes"] = tuple(target_classes)
        test = ast.Compare(
            left=var_expr,
            ops=[ast.NotIn()],
            comparators=[ast.Name(id=f"{prefix}_tgt_classes", ctx=ast.Load())],
        )
    return [ast.If(test=test, body=[fail_call], orelse=[])]


def _generate_scalar_check(
    var_expr, exp, fail_call, fn_globals, prefix, is_loop=False
):
    """
    Generates AST statements for checking a simple scalar or union of scalar types.
    """
    return _make_scalar_check_ast(
        var_expr,
        tuple(exp.keys()),
        fail_call,
        fn_globals,
        prefix,
        is_loop=is_loop,
    )


def _generate_uninitialized_class_check(
    var_expr, exp, fail_call, fn_globals, prefix
):
    target_classes, has_bare_type = _extract_uninit_class_info(exp)
    return _make_uninit_class_check_ast(
        var_expr,
        target_classes,
        has_bare_type,
        fail_call,
        fn_globals,
        prefix,
    )


def _generate_callable_check(var_expr, fail_call, callable_name="callable"):
    test = ast.UnaryOp(
        op=ast.Not(),
        operand=ast.Call(
            func=ast.Name(id=callable_name, ctx=ast.Load()),
            args=[var_expr],
            keywords=[],
        ),
    )
    return [ast.If(test=test, body=[fail_call], orelse=[])]


def _generate_typeddict_check(
    var_expr, exp, fail_call, fn_globals, prefix, sample_pct
):
    td_info = exp["__extra__"]["__typeddict__"]
    req_keys = td_info["required"]
    fields = td_info["fields"]

    outer_guard = _outer_type_guard(var_expr, "dict", fail_call)
    inner_stmts = []

    req_fields = [(fk, fexp) for fk, fexp in fields.items() if fk in req_keys]
    opt_fields = [
        (fk, fexp) for fk, fexp in fields.items() if fk not in req_keys
    ]

    if req_fields:
        req_assigns = []
        req_checks = []
        for i, (fk, fexp) in enumerate(req_fields):
            clean_fk = "".join(c if c.isalnum() else "_" for c in fk)
            val_id = f"{prefix}_req_{i}_{clean_fk}"
            req_assigns.append(
                ast.Assign(
                    targets=[ast.Name(id=val_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=fk),
                        ctx=ast.Load(),
                    ),
                )
            )
            val_expr = ast.Name(id=val_id, ctx=ast.Load())
            field_fail = _make_elem_fail_call(
                val_expr, fexp, val_id, fn_globals, fail_call
            )
            field_checks = generate_type_check_ast(
                val_expr,
                fexp,
                field_fail,
                fn_globals,
                val_id,
                sample_pct,
            )
            req_checks.extend(field_checks)

        inner_stmts.append(
            ast.Try(
                body=req_assigns,
                handlers=[
                    ast.ExceptHandler(
                        type=ast.Name(id="KeyError", ctx=ast.Load()),
                        name=None,
                        body=[fail_call],
                    )
                ],
                orelse=req_checks,
                finalbody=[],
            )
        )

    if opt_fields:
        sentinel_name = f"{prefix}_sentinel"
        fn_globals[sentinel_name] = object()
        for i, (fk, fexp) in enumerate(opt_fields):
            clean_fk = "".join(c if c.isalnum() else "_" for c in fk)
            val_id = f"{prefix}_opt_{i}_{clean_fk}"
            assign_opt = ast.Assign(
                targets=[ast.Name(id=val_id, ctx=ast.Store())],
                value=ast.Call(
                    func=ast.Attribute(
                        value=var_expr,
                        attr="get",
                        ctx=ast.Load(),
                    ),
                    args=[
                        ast.Constant(value=fk),
                        ast.Name(id=sentinel_name, ctx=ast.Load()),
                    ],
                    keywords=[],
                ),
            )
            val_expr = ast.Name(id=val_id, ctx=ast.Load())
            opt_field_fail = _make_elem_fail_call(
                val_expr, fexp, val_id, fn_globals, fail_call
            )
            field_checks = generate_type_check_ast(
                val_expr,
                fexp,
                opt_field_fail,
                fn_globals,
                val_id,
                sample_pct,
            )
            cond_check = ast.If(
                test=ast.Compare(
                    left=val_expr,
                    ops=[ast.IsNot()],
                    comparators=[ast.Name(id=sentinel_name, ctx=ast.Load())],
                ),
                body=field_checks,
                orelse=[],
            )
            inner_stmts.extend([assign_opt, cond_check])

    td_closed = td_info.get("closed", False)
    extra_items = td_info.get("extra_items")
    if td_closed:
        if not opt_fields:
            inner_stmts.append(
                ast.If(
                    test=ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        ops=[ast.NotEq()],
                        comparators=[ast.Constant(value=len(fields))],
                    ),
                    body=[fail_call],
                    orelse=[],
                )
            )
        else:
            known_name = f"{prefix}_known_keys"
            fn_globals[known_name] = frozenset(fields.keys())
            inner_stmts.append(
                ast.If(
                    test=ast.UnaryOp(
                        op=ast.Not(),
                        operand=ast.Call(
                            func=ast.Attribute(
                                value=ast.Name(id=known_name, ctx=ast.Load()),
                                attr="issuperset",
                                ctx=ast.Load(),
                            ),
                            args=[var_expr],
                            keywords=[],
                        ),
                    ),
                    body=[fail_call],
                    orelse=[],
                )
            )
    elif extra_items is not None:
        known_name = f"{prefix}_known_keys"
        fn_globals[known_name] = frozenset(fields.keys())
        ek_id = f"{prefix}_ek"
        ev_id = f"{prefix}_ev"
        ev_expr = ast.Name(id=ev_id, ctx=ast.Load())
        extra_fail = _make_elem_fail_call(
            ev_expr, extra_items, ev_id, fn_globals, fail_call
        )
        extra_checks = generate_type_check_ast(
            ev_expr,
            extra_items,
            extra_fail,
            fn_globals,
            ev_id,
            sample_pct,
            is_loop=True,
        )
        extra_loop = ast.For(
            target=ast.Tuple(
                elts=[
                    ast.Name(id=ek_id, ctx=ast.Store()),
                    ast.Name(id=ev_id, ctx=ast.Store()),
                ],
                ctx=ast.Store(),
            ),
            iter=ast.Call(
                func=ast.Attribute(
                    value=var_expr,
                    attr="items",
                    ctx=ast.Load(),
                ),
                args=[],
                keywords=[],
            ),
            body=[
                ast.If(
                    test=ast.Compare(
                        left=ast.Name(id=ek_id, ctx=ast.Load()),
                        ops=[ast.NotIn()],
                        comparators=[ast.Name(id=known_name, ctx=ast.Load())],
                    ),
                    body=extra_checks,
                    orelse=[],
                )
            ],
            orelse=[],
        )
        if not opt_fields:
            inner_stmts.append(
                ast.If(
                    test=ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        ops=[ast.Gt()],
                        comparators=[ast.Constant(value=len(fields))],
                    ),
                    body=[extra_loop],
                    orelse=[],
                )
            )
        else:
            inner_stmts.append(extra_loop)

    outer_guard.orelse = inner_stmts
    return [outer_guard]


def _outer_type_guard(var_expr, type_name, fail_stmt):
    """
    Generates class comparison and isinstance fallback guard for containers.
    """
    outer_class_test = ast.Compare(
        left=ast.Attribute(value=var_expr, attr="__class__", ctx=ast.Load()),
        ops=[ast.IsNot()],
        comparators=[ast.Name(id=type_name, ctx=ast.Load())],
    )
    outer_isinstance_test = ast.UnaryOp(
        op=ast.Not(),
        operand=ast.Call(
            func=ast.Name(id="isinstance", ctx=ast.Load()),
            args=[var_expr, ast.Name(id=type_name, ctx=ast.Load())],
            keywords=[],
        ),
    )
    return ast.If(
        test=ast.BoolOp(
            op=ast.And(), values=[outer_class_test, outer_isinstance_test]
        ),
        body=[fail_stmt],
        orelse=[],
    )


def _emit_strided_sequence_check(
    var_expr, loop_var_id, sub_checks, count_expr, prefix, fn_globals
):
    """
    Generates strided AST index checking with pseudo-random start offset for sequences.
    """
    fn_globals["_fast_quasi_rand"] = _fast_quasi_rand
    len_expr = ast.Call(
        func=ast.Name(id="len", ctx=ast.Load()),
        args=[var_expr],
        keywords=[],
    )
    step_var_id = f"{prefix}_step"
    start_var_id = f"{prefix}_start"
    idx_var_id = f"{prefix}_idx"

    step_calc = ast.Assign(
        targets=[ast.Name(id=step_var_id, ctx=ast.Store())],
        value=ast.Call(
            func=ast.Name(id="max", ctx=ast.Load()),
            args=[
                ast.Constant(value=1),
                ast.BinOp(
                    left=len_expr,
                    op=ast.FloorDiv(),
                    right=ast.Call(
                        func=ast.Name(id="max", ctx=ast.Load()),
                        args=[ast.Constant(value=1), count_expr],
                        keywords=[],
                    ),
                ),
            ],
            keywords=[],
        ),
    )

    start_calc = ast.Assign(
        targets=[ast.Name(id=start_var_id, ctx=ast.Store())],
        value=ast.Call(
            func=ast.Name(id="_fast_quasi_rand", ctx=ast.Load()),
            args=[ast.Name(id=step_var_id, ctx=ast.Load())],
            keywords=[],
        ),
    )

    range_loop = ast.For(
        target=ast.Name(id=idx_var_id, ctx=ast.Store()),
        iter=ast.Call(
            func=ast.Name(id="range", ctx=ast.Load()),
            args=[
                ast.Name(id=start_var_id, ctx=ast.Load()),
                len_expr,
                ast.Name(id=step_var_id, ctx=ast.Load()),
            ],
            keywords=[],
        ),
        body=[
            ast.Assign(
                targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                value=ast.Subscript(
                    value=var_expr,
                    slice=ast.Name(id=idx_var_id, ctx=ast.Load()),
                    ctx=ast.Load(),
                ),
            )
        ]
        + sub_checks,
        orelse=[],
    )

    return [step_calc, start_calc, range_loop]


def _make_elem_fail_call(var_expr, exp, prefix, fn_globals, parent_fail_call):
    if isinstance(parent_fail_call, ast.Return):
        return parent_fail_call
    param_name_expr = (
        parent_fail_call.value.args[3]
        if (
            isinstance(parent_fail_call, ast.Expr)
            and isinstance(parent_fail_call.value, ast.Call)
            and len(parent_fail_call.value.args) >= 4
        )
        else ast.Constant(value=prefix)
    )
    fn_globals[f"{prefix}_exp"] = exp
    return ast.Expr(
        value=ast.Call(
            func=ast.Name(id="_check_fn", ctx=ast.Load()),
            args=[
                ast.Name(id="__enf_self__", ctx=ast.Load()),
                var_expr,
                ast.Name(id=f"{prefix}_exp", ctx=ast.Load()),
                param_name_expr,
            ],
            keywords=[],
        )
    )


def _emit_set_superset_fallback(
    var_expr, sub_exp, loop_var_id, sub_checks, fail_stmt, prefix, fn_globals
):
    """
    Generates fast frozenset superset check fallback for pure Python mode.
    """
    elem_set = frozenset(sub_exp.keys())
    fn_globals[f"{prefix}_elem_set"] = elem_set

    for_loop = ast.For(
        target=ast.Name(id=loop_var_id, ctx=ast.Store()),
        iter=var_expr,
        body=sub_checks,
        orelse=[],
    )
    set_check = ast.If(
        test=ast.UnaryOp(
            op=ast.Not(),
            operand=ast.Call(
                func=ast.Attribute(
                    value=ast.Name(id=f"{prefix}_elem_set", ctx=ast.Load()),
                    attr="issuperset",
                    ctx=ast.Load(),
                ),
                args=[
                    ast.Call(
                        func=ast.Name(id="map", ctx=ast.Load()),
                        args=[
                            ast.Name(id="type", ctx=ast.Load()),
                            var_expr,
                        ],
                        keywords=[],
                    )
                ],
                keywords=[],
            ),
        ),
        body=[for_loop] if isinstance(fail_stmt, ast.Return) else [fail_stmt],
        orelse=[],
    )
    return [
        ast.If(
            test=ast.Compare(
                left=ast.Call(
                    func=ast.Name(id="len", ctx=ast.Load()),
                    args=[var_expr],
                    keywords=[],
                ),
                ops=[ast.LtE()],
                comparators=[ast.Constant(value=50)],
            ),
            body=[for_loop],
            orelse=[set_check],
        )
    ]


def _emit_sequence_check(
    var_expr, sub_exp, fail_stmt, loop_fail, fn_globals, prefix, sample_pct
):
    """
    Unified sequence checking logic for lists and variable-length tuples.
    """
    elem_is_simple = is_simple_type(sub_exp)
    loop_var_id = f"{prefix}_el"
    loop_var_expr = ast.Name(id=loop_var_id, ctx=ast.Load())
    elem_fail = _make_elem_fail_call(
        loop_var_expr, sub_exp, f"{prefix}_el", fn_globals, fail_stmt
    )
    sub_checks = generate_type_check_ast(
        loop_var_expr,
        sub_exp,
        elem_fail,
        fn_globals,
        f"{prefix}_el",
        sample_pct,
        is_loop=True,
    )

    if sample_pct == "first":
        return ast.If(
            test=var_expr,
            body=[
                ast.Assign(
                    targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=0),
                        ctx=ast.Load(),
                    ),
                )
            ]
            + sub_checks,
            orelse=[],
        )
    elif sample_pct == "last":
        return ast.If(
            test=var_expr,
            body=[
                ast.Assign(
                    targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=-1),
                        ctx=ast.Load(),
                    ),
                )
            ]
            + sub_checks,
            orelse=[],
        )
    elif sample_pct == "bookend":
        return ast.If(
            test=var_expr,
            body=[
                ast.Assign(
                    targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=0),
                        ctx=ast.Load(),
                    ),
                )
            ]
            + sub_checks
            + [
                ast.If(
                    test=ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        ops=[ast.Gt()],
                        comparators=[ast.Constant(value=1)],
                    ),
                    body=[
                        ast.Assign(
                            targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                            value=ast.Subscript(
                                value=var_expr,
                                slice=ast.Constant(value=-1),
                                ctx=ast.Load(),
                            ),
                        )
                    ]
                    + sub_checks,
                    orelse=[],
                )
            ],
            orelse=[],
        )
    elif sample_pct == "bookend_plus":
        fn_globals["_fast_quasi_rand"] = _fast_quasi_rand
        return ast.If(
            test=var_expr,
            body=[
                ast.Assign(
                    targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=0),
                        ctx=ast.Load(),
                    ),
                )
            ]
            + sub_checks
            + [
                ast.If(
                    test=ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        ops=[ast.Gt()],
                        comparators=[ast.Constant(value=1)],
                    ),
                    body=[
                        ast.Assign(
                            targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                            value=ast.Subscript(
                                value=var_expr,
                                slice=ast.Constant(value=-1),
                                ctx=ast.Load(),
                            ),
                        )
                    ]
                    + sub_checks
                    + [
                        ast.If(
                            test=ast.Compare(
                                left=ast.Call(
                                    func=ast.Name(id="len", ctx=ast.Load()),
                                    args=[var_expr],
                                    keywords=[],
                                ),
                                ops=[ast.Gt()],
                                comparators=[ast.Constant(value=2)],
                            ),
                            body=[
                                ast.Assign(
                                    targets=[
                                        ast.Name(
                                            id=loop_var_id, ctx=ast.Store()
                                        )
                                    ],
                                    value=ast.Subscript(
                                        value=var_expr,
                                        slice=ast.BinOp(
                                            left=ast.Constant(value=1),
                                            op=ast.Add(),
                                            right=ast.Call(
                                                func=ast.Name(
                                                    id="_fast_quasi_rand",
                                                    ctx=ast.Load(),
                                                ),
                                                args=[
                                                    ast.BinOp(
                                                        left=ast.Call(
                                                            func=ast.Name(
                                                                id="len",
                                                                ctx=ast.Load(),
                                                            ),
                                                            args=[var_expr],
                                                            keywords=[],
                                                        ),
                                                        op=ast.Sub(),
                                                        right=ast.Constant(
                                                            value=2
                                                        ),
                                                    )
                                                ],
                                                keywords=[],
                                            ),
                                        ),
                                        ctx=ast.Load(),
                                    ),
                                )
                            ]
                            + sub_checks,
                            orelse=[],
                        )
                    ],
                    orelse=[],
                )
            ],
            orelse=[],
        )
    elif sample_pct == 0:
        return ast.If(
            test=var_expr,
            body=[
                ast.Assign(
                    targets=[ast.Name(id=loop_var_id, ctx=ast.Store())],
                    value=ast.Call(
                        func=ast.Name(id="_choice", ctx=ast.Load()),
                        args=[var_expr],
                        keywords=[],
                    ),
                )
            ]
            + sub_checks,
            orelse=[],
        )
    elif sample_pct == 100:
        if elem_is_simple:
            if len(sub_exp) == 1:
                loop_elem_fail = ast.If(
                    test=ast.Constant(value=True),
                    body=[elem_fail, ast.Break()],
                    orelse=[],
                )
                sub_checks_fast = generate_type_check_ast(
                    loop_var_expr,
                    sub_exp,
                    loop_elem_fail,
                    fn_globals,
                    f"{prefix}_el",
                    sample_pct,
                    is_loop=True,
                    use_local_t0=True,
                )
                assign_locs = [
                    ast.Assign(
                        targets=[
                            ast.Name(
                                id=f"__loc_{prefix}_el_t0", ctx=ast.Store()
                            )
                        ],
                        value=ast.Name(id=f"{prefix}_el_t0", ctx=ast.Load()),
                    ),
                ]
                for_loop = ast.For(
                    target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                    iter=var_expr,
                    body=sub_checks_fast,
                    orelse=[],
                )
                return assign_locs + [for_loop]
            else:
                return _emit_set_superset_fallback(
                    var_expr,
                    sub_exp,
                    loop_var_id,
                    sub_checks,
                    fail_stmt,
                    prefix,
                    fn_globals,
                )
        else:
            return [
                ast.For(
                    target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                    iter=var_expr,
                    body=sub_checks,
                    orelse=[],
                )
            ]
    else:
        count_expr = _calc_sample_count_ast(
            var_expr, sample_pct, prefix, fn_globals
        )
        return _emit_strided_sequence_check(
            var_expr, loop_var_id, sub_checks, count_expr, prefix, fn_globals
        )


def generate_type_check_ast(
    var_expr,
    exp,
    fail_call,
    fn_globals,
    prefix,
    sample_pct,
    is_loop=False,
    use_local_t0=False,
):
    """
    Recursively generates AST check statements for an arbitrary type expression.
    Handles scalars, unions, lists, dicts, sets, and tuples at any nesting level.
    """
    if exp is None:
        return []

    if is_simple_type(exp):
        return _generate_scalar_check(
            var_expr, exp, fail_call, fn_globals, prefix, is_loop=use_local_t0
        )

    if is_self_type(exp):
        first_name = fn_globals.get("__enf_first_param_name")
        if first_name:
            first_expr = ast.Name(id=first_name, ctx=ast.Load())
            self_inst_cls = ast.IfExp(
                test=ast.Call(
                    func=ast.Name(id="isinstance", ctx=ast.Load()),
                    args=[first_expr, ast.Name(id="type", ctx=ast.Load())],
                    keywords=[],
                ),
                body=first_expr,
                orelse=ast.Attribute(
                    value=first_expr,
                    attr="__class__",
                    ctx=ast.Load(),
                ),
            )
            test = ast.UnaryOp(
                op=ast.Not(),
                operand=ast.Call(
                    func=ast.Name(id="isinstance", ctx=ast.Load()),
                    args=[var_expr, self_inst_cls],
                    keywords=[],
                ),
            )
            return [ast.If(test=test, body=[fail_call], orelse=[])]
        return [fail_call]

    if is_callable_type(exp):
        return _generate_callable_check(var_expr, fail_call)

    if is_uninitialized_class_type(exp):
        return _generate_uninitialized_class_check(
            var_expr, exp, fail_call, fn_globals, prefix
        )

    if is_typeddict_type(exp):
        return _generate_typeddict_check(
            var_expr, exp, fail_call, fn_globals, prefix, sample_pct
        )

    should_use_cpp = (
        _cpp is not None
        and not is_loop
        and (
            sample_pct not in ("first", "last", 0)
            or not can_specialize_type(exp)
        )
    )
    if should_use_cpp:
        try:
            cpp_validator = _cpp.create_validator(exp, sample_pct)
        except Exception:
            cpp_validator = None
        if cpp_validator is not None:
            fn_globals[f"{prefix}_cpp_val"] = cpp_validator
            return [
                ast.If(
                    test=ast.UnaryOp(
                        op=ast.Not(),
                        operand=ast.Call(
                            func=ast.Name(
                                id=f"{prefix}_cpp_val", ctx=ast.Load()
                            ),
                            args=[var_expr],
                            keywords=[],
                        ),
                    ),
                    body=[fail_call],
                    orelse=[],
                )
            ]

    fail_stmt = fail_call
    loop_fail = (
        ast.If(
            test=ast.Constant(value=True),
            body=[fail_call, ast.Break()],
            orelse=[],
        )
        if is_loop
        else fail_call
    )

    k = next(iter(exp))
    v = exp[k]

    if k in (list, set):
        type_name = k.__name__
        outer_type_guard = _outer_type_guard(var_expr, type_name, fail_stmt)

        if isinstance(v, list):
            variant_tests = [
                _generate_variant_test_ast(
                    var_expr, k, var, sample_pct, f"{prefix}_v{i}", fn_globals
                )
                for i, var in enumerate(v)
            ]
            content_check = ast.If(
                test=ast.UnaryOp(
                    op=ast.Not(),
                    operand=ast.BoolOp(op=ast.Or(), values=variant_tests),
                ),
                body=[fail_stmt],
                orelse=[],
            )
            return [outer_type_guard, content_check]

        if k is set:
            sub_exp = v
            elem_is_simple = is_simple_type(sub_exp)
            loop_var_id = f"{prefix}_el"
            loop_var_expr = ast.Name(id=loop_var_id, ctx=ast.Load())
            elem_fail = _make_elem_fail_call(
                loop_var_expr, sub_exp, f"{prefix}_el", fn_globals, fail_stmt
            )
            sub_checks = generate_type_check_ast(
                loop_var_expr,
                sub_exp,
                elem_fail,
                fn_globals,
                f"{prefix}_el",
                sample_pct,
                is_loop=True,
            )
            if sample_pct == 100:
                if elem_is_simple:
                    if len(sub_exp) == 1:
                        loop_elem_fail = ast.If(
                            test=ast.Constant(value=True),
                            body=[elem_fail, ast.Break()],
                            orelse=[],
                        )
                        sub_checks_fast = generate_type_check_ast(
                            loop_var_expr,
                            sub_exp,
                            loop_elem_fail,
                            fn_globals,
                            f"{prefix}_el",
                            sample_pct,
                            is_loop=True,
                            use_local_t0=True,
                        )
                        assign_locs = [
                            ast.Assign(
                                targets=[
                                    ast.Name(
                                        id=f"__loc_{prefix}_el_t0",
                                        ctx=ast.Store(),
                                    )
                                ],
                                value=ast.Name(
                                    id=f"{prefix}_el_t0", ctx=ast.Load()
                                ),
                            ),
                        ]
                        for_loop = ast.For(
                            target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                            iter=var_expr,
                            body=sub_checks_fast,
                            orelse=[],
                        )
                        content_check = assign_locs + [for_loop]
                    else:
                        content_check = _emit_set_superset_fallback(
                            var_expr,
                            sub_exp,
                            loop_var_id,
                            sub_checks,
                            fail_stmt,
                            prefix,
                            fn_globals,
                        )
                else:
                    content_check = [
                        ast.For(
                            target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                            iter=var_expr,
                            body=sub_checks,
                            orelse=[],
                        )
                    ]
            elif sample_pct in ("first", "last", 0):
                content_check = ast.For(
                    target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                    iter=var_expr,
                    body=sub_checks + [ast.Break()],
                    orelse=[],
                )
            else:
                count_expr = _calc_sample_count_ast(
                    var_expr, sample_pct, prefix, fn_globals
                )
                fn_globals["islice"] = islice
                content_check = ast.For(
                    target=ast.Name(id=loop_var_id, ctx=ast.Store()),
                    iter=ast.Call(
                        func=ast.Name(id="islice", ctx=ast.Load()),
                        args=[var_expr, count_expr],
                        keywords=[],
                    ),
                    body=sub_checks,
                    orelse=[],
                )
        else:
            content_check = _emit_sequence_check(
                var_expr,
                v,
                fail_stmt,
                loop_fail,
                fn_globals,
                prefix,
                sample_pct,
            )

        return [outer_type_guard] + (
            content_check
            if isinstance(content_check, list)
            else [content_check]
        )

    if k is dict:
        outer_type_guard = _outer_type_guard(var_expr, "dict", fail_stmt)

        if isinstance(v, list):
            variant_tests = [
                _generate_variant_test_ast(
                    var_expr, k, var, sample_pct, f"{prefix}_v{i}", fn_globals
                )
                for i, var in enumerate(v)
            ]
            content_check = ast.If(
                test=ast.UnaryOp(
                    op=ast.Not(),
                    operand=ast.BoolOp(op=ast.Or(), values=variant_tests),
                ),
                body=[fail_stmt],
                orelse=[],
            )
            return [outer_type_guard, content_check]

        k_exp, v_exp = v

        k_var_id = f"{prefix}_k"
        v_var_id = f"{prefix}_v"
        k_var_expr = ast.Name(id=k_var_id, ctx=ast.Load())
        v_var_expr = ast.Name(id=v_var_id, ctx=ast.Load())

        k_fail = _make_elem_fail_call(
            k_var_expr, k_exp, f"{prefix}_k", fn_globals, fail_stmt
        )
        v_fail = _make_elem_fail_call(
            v_var_expr, v_exp, f"{prefix}_v", fn_globals, fail_stmt
        )
        k_checks = generate_type_check_ast(
            k_var_expr,
            k_exp,
            k_fail,
            fn_globals,
            f"{prefix}_k",
            sample_pct,
            is_loop=True,
        )
        v_checks = generate_type_check_ast(
            v_var_expr,
            v_exp,
            v_fail,
            fn_globals,
            f"{prefix}_v",
            sample_pct,
            is_loop=True,
        )
        pair_checks = k_checks + v_checks
        if not pair_checks:
            return [outer_type_guard]

        pair_target = ast.Tuple(
            elts=[
                ast.Name(id=k_var_id, ctx=ast.Store()),
                ast.Name(id=v_var_id, ctx=ast.Store()),
            ],
            ctx=ast.Store(),
        )

        if k_checks and not v_checks:
            dict_iter_call = var_expr
            item_target = ast.Name(id=k_var_id, ctx=ast.Store())
            checks_to_run = k_checks
        elif not k_checks and v_checks:
            dict_iter_call = ast.Call(
                func=ast.Attribute(
                    value=var_expr, attr="values", ctx=ast.Load()
                ),
                args=[],
                keywords=[],
            )
            item_target = ast.Name(id=v_var_id, ctx=ast.Store())
            checks_to_run = v_checks
        else:
            dict_iter_call = ast.Call(
                func=ast.Attribute(
                    value=var_expr, attr="items", ctx=ast.Load()
                ),
                args=[],
                keywords=[],
            )
            item_target = pair_target
            checks_to_run = pair_checks

        if sample_pct == 100:
            content_check = ast.For(
                target=item_target,
                iter=dict_iter_call,
                body=checks_to_run,
                orelse=[],
            )
        elif sample_pct in ("first", "last", 0):
            if k_checks and v_checks:
                val_assign = ast.Assign(
                    targets=[ast.Name(id=v_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Name(id=k_var_id, ctx=ast.Load()),
                        ctx=ast.Load(),
                    ),
                )
                content_check = ast.For(
                    target=ast.Name(id=k_var_id, ctx=ast.Store()),
                    iter=var_expr,
                    body=k_checks + [val_assign] + v_checks + [ast.Break()],
                    orelse=[],
                )
            else:
                content_check = ast.For(
                    target=item_target,
                    iter=dict_iter_call,
                    body=checks_to_run + [ast.Break()],
                    orelse=[],
                )
        elif sample_pct == "bookend":
            it_var_id = f"{prefix}_it"
            it_expr = ast.Name(id=it_var_id, ctx=ast.Load())
            next_call = ast.Call(
                func=ast.Name(id="next", ctx=ast.Load()),
                args=[it_expr],
                keywords=[],
            )
            content_check = ast.If(
                test=var_expr,
                body=[
                    ast.Assign(
                        targets=[ast.Name(id=it_var_id, ctx=ast.Store())],
                        value=ast.Call(
                            func=ast.Name(id="iter", ctx=ast.Load()),
                            args=[dict_iter_call],
                            keywords=[],
                        ),
                    ),
                    ast.Assign(targets=[item_target], value=next_call),
                ]
                + checks_to_run
                + [
                    ast.If(
                        test=ast.Compare(
                            left=ast.Call(
                                func=ast.Name(id="len", ctx=ast.Load()),
                                args=[var_expr],
                                keywords=[],
                            ),
                            ops=[ast.Gt()],
                            comparators=[ast.Constant(value=1)],
                        ),
                        body=[
                            ast.Assign(targets=[item_target], value=next_call)
                        ]
                        + checks_to_run,
                        orelse=[],
                    )
                ],
                orelse=[],
            )
        elif sample_pct == "bookend_plus":
            it_var_id = f"{prefix}_it"
            it_expr = ast.Name(id=it_var_id, ctx=ast.Load())
            next_call = ast.Call(
                func=ast.Name(id="next", ctx=ast.Load()),
                args=[it_expr],
                keywords=[],
            )
            content_check = ast.If(
                test=var_expr,
                body=[
                    ast.Assign(
                        targets=[ast.Name(id=it_var_id, ctx=ast.Store())],
                        value=ast.Call(
                            func=ast.Name(id="iter", ctx=ast.Load()),
                            args=[dict_iter_call],
                            keywords=[],
                        ),
                    ),
                    ast.Assign(targets=[item_target], value=next_call),
                ]
                + checks_to_run
                + [
                    ast.If(
                        test=ast.Compare(
                            left=ast.Call(
                                func=ast.Name(id="len", ctx=ast.Load()),
                                args=[var_expr],
                                keywords=[],
                            ),
                            ops=[ast.Gt()],
                            comparators=[ast.Constant(value=1)],
                        ),
                        body=[
                            ast.Assign(targets=[item_target], value=next_call)
                        ]
                        + checks_to_run
                        + [
                            ast.If(
                                test=ast.Compare(
                                    left=ast.Call(
                                        func=ast.Name(id="len", ctx=ast.Load()),
                                        args=[var_expr],
                                        keywords=[],
                                    ),
                                    ops=[ast.Gt()],
                                    comparators=[ast.Constant(value=2)],
                                ),
                                body=[
                                    ast.Assign(
                                        targets=[item_target], value=next_call
                                    )
                                ]
                                + checks_to_run,
                                orelse=[],
                            )
                        ],
                        orelse=[],
                    )
                ],
                orelse=[],
            )
        elif sample_pct == 0:
            content_check = ast.If(
                test=var_expr,
                body=[
                    ast.Assign(
                        targets=[item_target],
                        value=ast.Call(
                            func=ast.Name(id="next", ctx=ast.Load()),
                            args=[
                                ast.Call(
                                    func=ast.Name(id="iter", ctx=ast.Load()),
                                    args=[dict_iter_call],
                                    keywords=[],
                                )
                            ],
                            keywords=[],
                        ),
                    )
                ]
                + checks_to_run,
                orelse=[],
            )
        else:
            count_expr = _calc_sample_count_ast(
                var_expr, sample_pct, prefix, fn_globals
            )
            fn_globals["islice"] = islice
            content_check = ast.For(
                target=item_target,
                iter=ast.Call(
                    func=ast.Name(id="islice", ctx=ast.Load()),
                    args=[dict_iter_call, count_expr],
                    keywords=[],
                ),
                body=checks_to_run,
                orelse=[],
            )

        return [outer_type_guard] + (
            content_check
            if isinstance(content_check, list)
            else [content_check]
        )

    if k is tuple:
        outer_type_guard = _outer_type_guard(var_expr, "tuple", fail_stmt)

        if isinstance(v, list):
            variant_tests = [
                _generate_variant_test_ast(
                    var_expr, k, var, sample_pct, f"{prefix}_v{i}", fn_globals
                )
                for i, var in enumerate(v)
            ]
            content_check = ast.If(
                test=ast.UnaryOp(
                    op=ast.Not(),
                    operand=ast.BoolOp(op=ast.Or(), values=variant_tests),
                ),
                body=[fail_stmt],
                orelse=[],
            )
            return [outer_type_guard, content_check]

        if isinstance(v, tuple) and len(v) == 2 and v[1] is True:
            # Variable-length tuple[T, ...]
            content_check = _emit_sequence_check(
                var_expr,
                v[0],
                fail_stmt,
                loop_fail,
                fn_globals,
                prefix,
                sample_pct,
            )
            return [outer_type_guard] + (
                content_check
                if isinstance(content_check, list)
                else [content_check]
            )

        elif (
            isinstance(v, tuple)
            and len(v) == 2
            and v[1] is False
            and isinstance(v[0], tuple)
        ):
            # Fixed-length tuple[T1, T2, ...]
            elem_exps = v[0]
            expected_len = len(elem_exps)
            outer_test = ast.BoolOp(
                op=ast.Or(),
                values=[
                    ast.BoolOp(
                        op=ast.And(),
                        values=[
                            ast.Compare(
                                left=ast.Attribute(
                                    value=var_expr,
                                    attr="__class__",
                                    ctx=ast.Load(),
                                ),
                                ops=[ast.IsNot()],
                                comparators=[
                                    ast.Name(id="tuple", ctx=ast.Load())
                                ],
                            ),
                            ast.UnaryOp(
                                op=ast.Not(),
                                operand=ast.Call(
                                    func=ast.Name(
                                        id="isinstance", ctx=ast.Load()
                                    ),
                                    args=[
                                        var_expr,
                                        ast.Name(id="tuple", ctx=ast.Load()),
                                    ],
                                    keywords=[],
                                ),
                            ),
                        ],
                    ),
                    ast.Compare(
                        left=ast.Call(
                            func=ast.Name(id="len", ctx=ast.Load()),
                            args=[var_expr],
                            keywords=[],
                        ),
                        ops=[ast.NotEq()],
                        comparators=[ast.Constant(value=expected_len)],
                    ),
                ],
            )
            outer_type_guard = ast.If(
                test=outer_test, body=[fail_stmt], orelse=[]
            )

            elem_checks = []
            for j, item_exp in enumerate(elem_exps):
                t_var_id = f"{prefix}_t{j}"
                t_var_expr = ast.Name(id=t_var_id, ctx=ast.Load())
                elem_assign = ast.Assign(
                    targets=[ast.Name(id=t_var_id, ctx=ast.Store())],
                    value=ast.Subscript(
                        value=var_expr,
                        slice=ast.Constant(value=j),
                        ctx=ast.Load(),
                    ),
                )
                t_fail = _make_elem_fail_call(
                    t_var_expr,
                    item_exp,
                    f"{prefix}_t{j}",
                    fn_globals,
                    fail_stmt,
                )
                t_checks = generate_type_check_ast(
                    t_var_expr,
                    item_exp,
                    t_fail,
                    fn_globals,
                    f"{prefix}_t{j}",
                    sample_pct,
                )
                elem_checks.extend([elem_assign] + t_checks)

            return [outer_type_guard] + elem_checks

    return [fail_stmt]


def build_specialized_call(
    fn,
    posonly_names,
    pos_names,
    kwonly_names,
    vararg_name,
    kwarg_name,
    defaults,
    kwdefaults,
    param_exps,
    check_type_fn,
    sample_pct,
    get_sample_indices_fn,
    get_sample_keys_fn,
    ret_mode,
    ret_t0=None,
    ret_t1=None,
    ret_types=None,
    ret_exp=None,
):
    """
    Generates a specialized __call__ method using dynamic AST compilation.
    Supports positional, positional-only, keyword-only, and variadic (*args, **kwargs) parameters.
    Zero eval() or exec().
    """
    fn_globals = {
        "_fn": fn,
        "_check_fn": check_type_fn,
        "isinstance": isinstance,
        "len": len,
        "range": range,
        "set": set,
        "map": map,
        "type": type,
        "list": list,
        "dict": dict,
        "tuple": tuple,
        "islice": islice,
        "enumerate": enumerate,
        "next": next,
        "iter": iter,
        "reversed": reversed,
        "int": int,
        "max": max,
        "_choice": _choice,
        "_fast_quasi_rand": _fast_quasi_rand,
        "_random_set_item": _random_set_item,
        "_log_count": _log_count,
        "_get_sample_indices": get_sample_indices_fn,
        "_get_sample_keys": get_sample_keys_fn,
    }

    first_param_name = (
        posonly_names[0]
        if posonly_names
        else (pos_names[0] if pos_names else None)
    )
    if first_param_name:
        fn_globals["__enf_first_param_name"] = first_param_name

    if posonly_names:
        posonlyargs = [ast.arg(arg="__enf_self__")] + [
            ast.arg(arg=name) for name in posonly_names
        ]
        args = [ast.arg(arg=name) for name in pos_names]
    else:
        posonlyargs = []
        args = [ast.arg(arg="__enf_self__")] + [
            ast.arg(arg=name) for name in pos_names
        ]

    kwonlyargs = [ast.arg(arg=name) for name in kwonly_names]
    kw_defaults = [None] * len(kwonly_names)
    vararg = ast.arg(arg=vararg_name) if vararg_name else None
    kwarg = ast.arg(arg=kwarg_name) if kwarg_name else None

    body = []

    check_params = list(posonly_names) + list(pos_names) + list(kwonly_names)
    if vararg_name and vararg_name in param_exps:
        check_params.append(vararg_name)
    if kwarg_name and kwarg_name in param_exps:
        check_params.append(kwarg_name)

    for i, name in enumerate(check_params):
        exp = param_exps.get(name)
        if exp is None:
            continue

        fn_globals[f"_param_exp_{i}"] = exp
        fail_call = ast.Expr(
            value=ast.Call(
                func=ast.Name(id="_check_fn", ctx=ast.Load()),
                args=[
                    ast.Name(id="__enf_self__", ctx=ast.Load()),
                    ast.Name(id=name, ctx=ast.Load()),
                    ast.Name(id=f"_param_exp_{i}", ctx=ast.Load()),
                    ast.Constant(value=name),
                ],
                keywords=[],
            )
        )

        var_expr = ast.Name(id=name, ctx=ast.Load())
        param_checks = generate_type_check_ast(
            var_expr,
            exp,
            fail_call,
            fn_globals,
            f"_p{i}",
            sample_pct,
        )
        body.extend(param_checks)

    call_args_fixed = [
        ast.Name(id=name, ctx=ast.Load())
        for name in list(posonly_names) + list(pos_names)
    ]
    call_kw_fixed = [
        ast.keyword(arg=name, value=ast.Name(id=name, ctx=ast.Load()))
        for name in kwonly_names
    ]

    if not vararg_name and not kwarg_name:
        fn_call = ast.Call(
            func=ast.Name(id="_fn", ctx=ast.Load()),
            args=call_args_fixed,
            keywords=call_kw_fixed,
        )
    elif vararg_name and not kwarg_name:
        call_args_starred = list(call_args_fixed) + [
            ast.Starred(
                value=ast.Name(id=vararg_name, ctx=ast.Load()), ctx=ast.Load()
            )
        ]
        fn_call = ast.IfExp(
            test=ast.Name(id=vararg_name, ctx=ast.Load()),
            body=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_starred,
                keywords=call_kw_fixed,
            ),
            orelse=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_fixed,
                keywords=call_kw_fixed,
            ),
        )
    elif kwarg_name and not vararg_name:
        call_kw_starred = list(call_kw_fixed) + [
            ast.keyword(arg=None, value=ast.Name(id=kwarg_name, ctx=ast.Load()))
        ]
        fn_call = ast.IfExp(
            test=ast.Name(id=kwarg_name, ctx=ast.Load()),
            body=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_fixed,
                keywords=call_kw_starred,
            ),
            orelse=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_fixed,
                keywords=call_kw_fixed,
            ),
        )
    else:
        call_args_starred = list(call_args_fixed) + [
            ast.Starred(
                value=ast.Name(id=vararg_name, ctx=ast.Load()), ctx=ast.Load()
            )
        ]
        call_kw_starred = list(call_kw_fixed) + [
            ast.keyword(arg=None, value=ast.Name(id=kwarg_name, ctx=ast.Load()))
        ]
        fn_call = ast.IfExp(
            test=ast.BoolOp(
                op=ast.Or(),
                values=[
                    ast.Name(id=vararg_name, ctx=ast.Load()),
                    ast.Name(id=kwarg_name, ctx=ast.Load()),
                ],
            ),
            body=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_starred,
                keywords=call_kw_starred,
            ),
            orelse=ast.Call(
                func=ast.Name(id="_fn", ctx=ast.Load()),
                args=call_args_fixed,
                keywords=call_kw_fixed,
            ),
        )

    if ret_mode == 0:
        body.append(ast.Return(value=fn_call))
    elif ret_mode == 1:
        fn_globals["_ret_exp"] = ret_exp
        body.append(
            ast.Assign(
                targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                value=fn_call,
            )
        )
        body.append(
            ast.If(
                test=ast.Compare(
                    left=ast.Name(id="__enf_res__", ctx=ast.Load()),
                    ops=[ast.Is()],
                    comparators=[ast.Constant(value=None)],
                ),
                body=[
                    ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
                ],
                orelse=[],
            )
        )
        body.append(
            ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_check_fn", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_self__", ctx=ast.Load()),
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        ast.Name(id="_ret_exp", ctx=ast.Load()),
                        ast.Constant(value="return"),
                    ],
                    keywords=[],
                )
            )
        )
        body.append(
            ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
        )
    elif ret_mode == 3 and first_param_name:
        fn_globals["_ret_exp"] = ret_exp
        body.append(
            ast.Assign(
                targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                value=fn_call,
            )
        )
        first_expr = ast.Name(id=first_param_name, ctx=ast.Load())
        self_inst_cls = ast.IfExp(
            test=ast.Call(
                func=ast.Name(id="isinstance", ctx=ast.Load()),
                args=[first_expr, ast.Name(id="type", ctx=ast.Load())],
                keywords=[],
            ),
            body=first_expr,
            orelse=ast.Attribute(
                value=first_expr,
                attr="__class__",
                ctx=ast.Load(),
            ),
        )
        body.append(
            ast.If(
                test=ast.Call(
                    func=ast.Name(id="isinstance", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        self_inst_cls,
                    ],
                    keywords=[],
                ),
                body=[
                    ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
                ],
                orelse=[],
            )
        )
        body.append(
            ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_check_fn", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_self__", ctx=ast.Load()),
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        ast.Name(id="_ret_exp", ctx=ast.Load()),
                        ast.Constant(value="return"),
                    ],
                    keywords=[],
                )
            )
        )
        body.append(
            ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
        )
    elif ret_mode == 5:
        fn_globals["_ret_exp"] = ret_exp
        body.append(
            ast.Assign(
                targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                value=fn_call,
            )
        )
        body.append(
            ast.If(
                test=ast.Call(
                    func=ast.Name(id="callable", ctx=ast.Load()),
                    args=[ast.Name(id="__enf_res__", ctx=ast.Load())],
                    keywords=[],
                ),
                body=[
                    ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
                ],
                orelse=[],
            )
        )
        body.append(
            ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_check_fn", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_self__", ctx=ast.Load()),
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        ast.Name(id="_ret_exp", ctx=ast.Load()),
                        ast.Constant(value="return"),
                    ],
                    keywords=[],
                )
            )
        )
        body.append(
            ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
        )
    elif ret_mode == 6:
        fn_globals["_ret_exp"] = ret_exp
        body.append(
            ast.Assign(
                targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                value=fn_call,
            )
        )
        ret_res_expr = ast.Name(id="__enf_res__", ctx=ast.Load())
        ret_fail_call = ast.Expr(
            value=ast.Call(
                func=ast.Name(id="_check_fn", ctx=ast.Load()),
                args=[
                    ast.Name(id="__enf_self__", ctx=ast.Load()),
                    ret_res_expr,
                    ast.Name(id="_ret_exp", ctx=ast.Load()),
                    ast.Constant(value="return"),
                ],
                keywords=[],
            )
        )
        ret_checks = generate_type_check_ast(
            ret_res_expr,
            ret_exp,
            ret_fail_call,
            fn_globals,
            "_ret",
            sample_pct,
        )
        body.extend(ret_checks)
        body.append(
            ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
        )
    else:
        fn_globals["_ret_t0"] = ret_t0
        fn_globals["_ret_t1"] = ret_t1
        fn_globals["_ret_types"] = ret_types
        fn_globals["_ret_exp"] = ret_exp

        body.append(
            ast.Assign(
                targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                value=fn_call,
            )
        )
        ret_class = ast.Attribute(
            value=ast.Name(id="__enf_res__", ctx=ast.Load()),
            attr="__class__",
            ctx=ast.Load(),
        )
        ret_check_test = ast.BoolOp(
            op=ast.Or(),
            values=[
                ast.Compare(
                    left=ret_class,
                    ops=[ast.Is()],
                    comparators=[ast.Name(id="_ret_t0", ctx=ast.Load())],
                ),
                ast.Compare(
                    left=ret_class,
                    ops=[ast.Is()],
                    comparators=[ast.Name(id="_ret_t1", ctx=ast.Load())],
                ),
                ast.Call(
                    func=ast.Name(id="isinstance", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        ast.Name(id="_ret_types", ctx=ast.Load()),
                    ],
                    keywords=[],
                ),
            ],
        )
        body.append(
            ast.If(
                test=ret_check_test,
                body=[
                    ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
                ],
                orelse=[],
            )
        )
        body.append(
            ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_check_fn", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_self__", ctx=ast.Load()),
                        ast.Name(id="__enf_res__", ctx=ast.Load()),
                        ast.Name(id="_ret_exp", ctx=ast.Load()),
                        ast.Constant(value="return"),
                    ],
                    keywords=[],
                )
            )
        )
        body.append(
            ast.Return(value=ast.Name(id="__enf_res__", ctx=ast.Load()))
        )

    cache_key = (
        tuple(posonly_names),
        tuple(pos_names),
        tuple(kwonly_names),
        vararg_name,
        kwarg_name,
        sample_pct,
        ret_mode,
        _freeze_exp(ret_exp),
        tuple(
            (name, _freeze_exp(param_exps.get(name))) for name in check_params
        ),
        _cpp is not None,
    )

    func_code = _CODE_CACHE.get(cache_key)
    if func_code is None:
        fn_def = ast.FunctionDef(
            name="__call__",
            args=ast.arguments(
                posonlyargs=posonlyargs,
                args=args,
                vararg=vararg,
                kwonlyargs=kwonlyargs,
                kw_defaults=kw_defaults,
                kwarg=kwarg,
                defaults=[],
            ),
            body=body,
            decorator_list=[],
        )
        module = ast.Module(body=[fn_def], type_ignores=[])
        _fast_fix_locations(module)
        code_mod = compile(module, "<type_enforced_specialized>", "exec")
        func_code = [
            c
            for c in code_mod.co_consts
            if isinstance(c, types.CodeType) and c.co_name == "__call__"
        ][0]
        _CODE_CACHE[cache_key] = func_code

    call_method = types.FunctionType(
        func_code, fn_globals, name="__call__", argdefs=defaults
    )
    if kwdefaults:
        call_method.__kwdefaults__ = kwdefaults

    return call_method


class _ReturnTransformer(ast.NodeTransformer):
    def __init__(self, make_ret_check):
        self.make_ret_check = make_ret_check

    def visit_FunctionDef(self, node):
        return node

    def visit_AsyncFunctionDef(self, node):
        return node

    def visit_Lambda(self, node):
        return node

    def visit_Return(self, node):
        val_expr = (
            node.value if node.value is not None else ast.Constant(value=None)
        )
        if isinstance(val_expr, (ast.Name, ast.Constant)):
            checks = self.make_ret_check(val_expr)
            if not checks:
                return node
            stmts = list(checks)
            stmts.append(ast.Return(value=val_expr))
        else:
            res_var = ast.Name(id="__enf_res__", ctx=ast.Load())
            checks = self.make_ret_check(res_var)
            if not checks:
                return node
            stmts = [
                ast.Assign(
                    targets=[ast.Name(id="__enf_res__", ctx=ast.Store())],
                    value=val_expr,
                )
            ]
            stmts.extend(checks)
            stmts.append(ast.Return(value=res_var))
        for s in stmts:
            ast.copy_location(s, node)
        return stmts


def _transform_body_returns(body, make_ret_check):
    transformer = _ReturnTransformer(make_ret_check)
    new_body = []
    for stmt in body:
        res = transformer.visit(stmt)
        if isinstance(res, list):
            new_body.extend(res)
        elif res is not None:
            new_body.append(res)
    return new_body


def build_inlined_code(enforcer, fn):
    """
    Attempts to compile an inlined single-frame specialized code object for fn.
    Returns the compiled code object if successful, or None if inlining is not possible
    (e.g. source unavailable, complex containers, or dynamic types requiring C++ validation).
    """
    if not isinstance(fn, types.FunctionType):
        return None

    if fn.__code__.co_freevars:
        return None

    if inspect.isgeneratorfunction(fn) or inspect.iscoroutinefunction(fn):
        return None

    try:
        lines, start_lineno = inspect.getsourcelines(fn)
        src = "".join(lines)
    except (OSError, TypeError):
        return None

    src = textwrap.dedent(src)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None

    if not tree.body or not isinstance(
        tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        return None

    ast.increment_lineno(tree, start_lineno - 1)
    func_def = tree.body[0]
    func_def.decorator_list = []

    enforcer.__get_checkable_types__()
    checkable = enforcer.__checkable_types__
    ret_exp = enforcer.__return_type__

    prefix = f"__enf_{func_def.name}_{id(enforcer)}"
    isinstance_name = f"{prefix}_isinstance"
    type_name = f"{prefix}_type"
    callable_name = f"{prefix}_callable"
    len_name = f"{prefix}_len"

    ns = {
        isinstance_name: isinstance,
        type_name: type,
        callable_name: callable,
        len_name: len,
        f"{prefix}_check_fn": enforcer.__check_type__,
    }
    col_builtins = None

    check_stmts = []

    co = fn.__code__
    has_varargs = bool(co.co_flags & 0x04)
    has_varkw = bool(co.co_flags & 0x08)
    total_args = co.co_argcount + co.co_kwonlyargcount
    if has_varargs or has_varkw:
        if _cpp is not None:
            return None
        extra_idx = total_args
        if has_varargs:
            if co.co_varnames[extra_idx] in checkable:
                return None
            extra_idx += 1
        if has_varkw:
            if co.co_varnames[extra_idx] in checkable:
                return None
    max_inline_args = 3 if _cpp is not None else 12
    if total_args > max_inline_args:
        return None
    param_names = list(co.co_varnames[:total_args])
    param_names_set = set(param_names)
    first_p = param_names[0] if param_names else None

    for p in param_names:
        if p in ("self", "cls") and p not in checkable:
            continue
        exp = checkable.get(p)
        if exp is None:
            continue

        var_name = ast.Name(id=p, ctx=ast.Load())
        fail_call = ast.Expr(
            value=ast.Call(
                func=ast.Name(id=f"{prefix}_check_fn", ctx=ast.Load()),
                args=[
                    var_name,
                    ast.Name(id=f"{prefix}_exp_{p}", ctx=ast.Load()),
                    ast.Constant(value=p),
                ],
                keywords=[],
            )
        )
        ns[f"{prefix}_exp_{p}"] = exp

        if is_simple_type(exp):
            types_tuple = tuple(exp.keys())
            if _cpp is not None and len(types_tuple) > 1:
                return None
            check_stmts.extend(
                _make_scalar_check_ast(
                    var_name,
                    types_tuple,
                    fail_call,
                    ns,
                    f"{prefix}_{p}",
                    isinstance_name=isinstance_name,
                    type_name=type_name,
                    len_name=len_name,
                    inline_fn=fn,
                )
            )
        elif is_uninitialized_class_type(exp):
            target_classes, has_bare_type = _extract_uninit_class_info(exp)
            check_stmts.extend(
                _make_uninit_class_check_ast(
                    var_name,
                    target_classes,
                    has_bare_type,
                    fail_call,
                    ns,
                    f"{prefix}_{p}",
                    isinstance_name=isinstance_name,
                    type_name=type_name,
                )
            )
        elif is_callable_type(exp):
            check_stmts.append(
                _generate_callable_check(
                    var_name, fail_call, callable_name=callable_name
                )[0]
            )
        elif is_self_type(exp):
            if p == first_p:
                continue
            target_cls = getattr(enforcer, "__self_type__", None)
            if target_cls is not None:
                ns[f"{prefix}_self_cls_{p}"] = target_cls
                cls_expr = ast.Name(id=f"{prefix}_self_cls_{p}", ctx=ast.Load())
            elif first_p:
                cls_expr = ast.Attribute(
                    value=ast.Name(id=first_p, ctx=ast.Load()),
                    attr="__class__",
                    ctx=ast.Load(),
                )
            else:
                return None
            var_class = ast.Attribute(
                value=var_name, attr="__class__", ctx=ast.Load()
            )
            chk = ast.If(
                test=ast.Compare(
                    left=var_class,
                    ops=[ast.IsNot()],
                    comparators=[cls_expr],
                ),
                body=[
                    ast.If(
                        test=ast.UnaryOp(
                            op=ast.Not(),
                            operand=ast.Call(
                                func=ast.Name(
                                    id=isinstance_name, ctx=ast.Load()
                                ),
                                args=[var_name, cls_expr],
                                keywords=[],
                            ),
                        ),
                        body=[fail_call],
                        orelse=[],
                    )
                ],
                orelse=[],
            )
            check_stmts.append(chk)
        elif _cpp is None and can_specialize_type(exp):
            if col_builtins is None:
                col_builtins = {
                    "isinstance": isinstance,
                    "len": len,
                    "range": range,
                    "set": set,
                    "map": map,
                    "type": type,
                    "list": list,
                    "dict": dict,
                    "tuple": tuple,
                    "islice": islice,
                    "enumerate": enumerate,
                    "next": next,
                    "iter": iter,
                    "reversed": reversed,
                    "int": int,
                    "max": max,
                    "callable": callable,
                    "KeyError": KeyError,
                    "_choice": _choice,
                    "_fast_quasi_rand": _fast_quasi_rand,
                    "_random_set_item": _random_set_item,
                    "_log_count": _log_count,
                    "_get_sample_indices": enforcer.__get_sample_indices__,
                    "_get_sample_keys": enforcer.__get_sample_keys__,
                    "_check_fn": type(enforcer).__check_type__,
                    "__enf_self__": enforcer,
                }
                if param_names_set & col_builtins.keys():
                    return None
                ns.update(col_builtins)
            col_fail_call = ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="_check_fn", ctx=ast.Load()),
                    args=[
                        ast.Name(id="__enf_self__", ctx=ast.Load()),
                        var_name,
                        ast.Name(id=f"{prefix}_exp_{p}", ctx=ast.Load()),
                        ast.Constant(value=p),
                    ],
                    keywords=[],
                )
            )
            check_stmts.extend(
                generate_type_check_ast(
                    var_name,
                    exp,
                    col_fail_call,
                    ns,
                    f"{prefix}_{p}",
                    enforcer.__iterable_sample_pct__,
                )
            )
        else:
            return None

    make_ret_check = None
    if ret_exp is not None:
        ns[f"{prefix}_ret_exp"] = ret_exp

        def make_fail_ret(res_expr):
            return ast.Expr(
                value=ast.Call(
                    func=ast.Name(id=f"{prefix}_check_fn", ctx=ast.Load()),
                    args=[
                        res_expr,
                        ast.Name(id=f"{prefix}_ret_exp", ctx=ast.Load()),
                        ast.Constant(value="return"),
                    ],
                    keywords=[],
                )
            )

        if (
            len(ret_exp) == 1
            and type(None) in ret_exp
            and ret_exp[type(None)] is None
        ):

            def make_ret_check(res_expr):
                if (
                    res_expr is None
                    or (
                        isinstance(res_expr, ast.Constant)
                        and res_expr.value is None
                    )
                    or (
                        isinstance(res_expr, ast.Name) and res_expr.id == "None"
                    )
                ):
                    return []
                if isinstance(res_expr, ast.Constant):
                    return [make_fail_ret(res_expr)]
                return [
                    ast.If(
                        test=ast.Compare(
                            left=res_expr,
                            ops=[ast.IsNot()],
                            comparators=[ast.Constant(value=None)],
                        ),
                        body=[make_fail_ret(res_expr)],
                        orelse=[],
                    )
                ]

        elif is_self_type(ret_exp) and first_p:

            def make_ret_check(res_expr):
                if isinstance(res_expr, ast.Name) and res_expr.id == first_p:
                    return []
                if isinstance(res_expr, ast.Constant):
                    return [make_fail_ret(res_expr)]
                target_cls = getattr(enforcer, "__self_type__", None)
                if target_cls is not None:
                    ns[f"{prefix}_ret_self_cls"] = target_cls
                    cls_expr = ast.Name(
                        id=f"{prefix}_ret_self_cls", ctx=ast.Load()
                    )
                else:
                    cls_expr = ast.Attribute(
                        value=ast.Name(id=first_p, ctx=ast.Load()),
                        attr="__class__",
                        ctx=ast.Load(),
                    )
                ret_var_class = ast.Attribute(
                    value=res_expr, attr="__class__", ctx=ast.Load()
                )
                return [
                    ast.If(
                        test=ast.Compare(
                            left=ret_var_class,
                            ops=[ast.IsNot()],
                            comparators=[cls_expr],
                        ),
                        body=[
                            ast.If(
                                test=ast.UnaryOp(
                                    op=ast.Not(),
                                    operand=ast.Call(
                                        func=ast.Name(
                                            id=isinstance_name, ctx=ast.Load()
                                        ),
                                        args=[res_expr, cls_expr],
                                        keywords=[],
                                    ),
                                ),
                                body=[make_fail_ret(res_expr)],
                                orelse=[],
                            )
                        ],
                        orelse=[],
                    )
                ]

        elif is_simple_type(ret_exp):
            ret_types_tuple = tuple(ret_exp.keys())
            if _cpp is not None and len(ret_types_tuple) > 1:
                return None

            def make_ret_check(res_expr):
                if isinstance(res_expr, ast.Constant):
                    if isinstance(res_expr.value, ret_types_tuple):
                        return []
                    return [make_fail_ret(res_expr)]
                if (
                    (
                        isinstance(res_expr, ast.JoinedStr)
                        and issubclass(str, ret_types_tuple)
                    )
                    or (
                        isinstance(res_expr, (ast.List, ast.ListComp))
                        and issubclass(list, ret_types_tuple)
                    )
                    or (
                        isinstance(res_expr, (ast.Dict, ast.DictComp))
                        and issubclass(dict, ret_types_tuple)
                    )
                    or (
                        isinstance(res_expr, (ast.Set, ast.SetComp))
                        and issubclass(set, ret_types_tuple)
                    )
                    or (
                        isinstance(res_expr, ast.Tuple)
                        and issubclass(tuple, ret_types_tuple)
                    )
                    or (
                        isinstance(res_expr, ast.UnaryOp)
                        and isinstance(res_expr.op, ast.Not)
                        and issubclass(bool, ret_types_tuple)
                    )
                ):
                    return []
                return _make_scalar_check_ast(
                    res_expr,
                    ret_types_tuple,
                    make_fail_ret(res_expr),
                    ns,
                    f"{prefix}_ret",
                    isinstance_name=isinstance_name,
                    type_name=type_name,
                    len_name=len_name,
                    inline_fn=fn,
                )

        elif is_uninitialized_class_type(ret_exp):
            target_classes, has_bare_type = _extract_uninit_class_info(ret_exp)

            def make_ret_check(res_expr):
                if isinstance(res_expr, ast.Constant):
                    if has_bare_type or object in target_classes:
                        if isinstance(res_expr.value, type):
                            return []
                    elif res_expr.value in target_classes:
                        return []
                    return [make_fail_ret(res_expr)]
                return _make_uninit_class_check_ast(
                    res_expr,
                    target_classes,
                    has_bare_type,
                    make_fail_ret(res_expr),
                    ns,
                    f"{prefix}_ret",
                    isinstance_name=isinstance_name,
                    type_name=type_name,
                )

        elif is_callable_type(ret_exp):

            def make_ret_check(res_expr):
                if isinstance(res_expr, ast.Constant):
                    if callable(res_expr.value):
                        return []
                    return [make_fail_ret(res_expr)]
                return [
                    ast.If(
                        test=ast.UnaryOp(
                            op=ast.Not(),
                            operand=ast.Call(
                                func=ast.Name(id=callable_name, ctx=ast.Load()),
                                args=[res_expr],
                                keywords=[],
                            ),
                        ),
                        body=[make_fail_ret(res_expr)],
                        orelse=[],
                    )
                ]

        else:
            return None

    sentinel_map = {}
    name_to_sentinel = {}

    class _InlinedConstTransformer(ast.NodeTransformer):
        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load) and node.id in ns:
                if node.id not in name_to_sentinel:
                    sentinel = (
                        f"__enf_c_{id(enforcer)}_{len(name_to_sentinel)}__"
                    )
                    name_to_sentinel[node.id] = sentinel
                    sentinel_map[sentinel] = ns[node.id]
                else:
                    sentinel = name_to_sentinel[node.id]
                return ast.copy_location(ast.Constant(value=sentinel), node)
            return node

    transformer = _InlinedConstTransformer()
    check_stmts = [transformer.visit(s) for s in check_stmts]

    if make_ret_check is not None:
        func_def.body = _transform_body_returns(
            func_def.body,
            lambda res_expr: [
                transformer.visit(s) for s in make_ret_check(res_expr)
            ],
        )

    func_def.body = check_stmts + func_def.body
    tree = ast.fix_missing_locations(tree)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        code_mod = compile(tree, fn.__code__.co_filename, "exec")
    compiled_code = [
        c
        for c in code_mod.co_consts
        if isinstance(c, types.CodeType) and c.co_name == func_def.name
    ][0]

    if sentinel_map:
        new_consts = tuple(
            sentinel_map.get(c, c) if isinstance(c, str) else c
            for c in compiled_code.co_consts
        )
        compiled_code = compiled_code.replace(co_consts=new_consts)

    return compiled_code
