"""Turn a runtime value into text a person can reason about, or refuse.

A question is only fair if everything the function saw is on the screen. So this shows a value
completely or raises `Unshowable`: there is no "<object at 0x7f...>" and no truncation.

Runs inside the target project's interpreter: standard library only, Python 3.9+.
"""

import dataclasses
import datetime
import decimal
import enum
import fractions
import os
import pathlib
import sys
import types
import uuid

ATOMS = (bool, int, str, bytes, complex, range, type(Ellipsis), type(NotImplemented))
BY_REPR = (decimal.Decimal, fractions.Fraction, uuid.UUID, datetime.date, datetime.datetime,
           datetime.time, datetime.timedelta, datetime.timezone)
MAX_CHARS = 400
MAX_DEPTH = 6


class Unshowable(ValueError):
    pass


def _is_project_type(cls, root):
    module = sys.modules.get(cls.__module__)
    path = getattr(module, "__file__", None)
    return bool(path) and os.path.realpath(path).startswith(root + os.sep)


def show(value, root, depth=0, seen=()):
    if depth > MAX_DEPTH or id(value) in seen:
        raise Unshowable("too deep or self-referential")
    cls = type(value)
    if value is None or cls in ATOMS:
        text = repr(value)
    elif cls is float:
        if value != value:
            raise Unshowable("nan is not equal to itself")
        text = repr(value)
    elif cls in BY_REPR:
        text = repr(value)
    elif isinstance(value, pathlib.PurePath):
        text = "Path(%r)" % str(value)
    elif isinstance(value, enum.Enum):
        text = "%s.%s" % (cls.__name__, value.name)
    elif isinstance(value, type):
        text = value.__qualname__
    elif isinstance(value, (types.BuiltinFunctionType, types.FunctionType)):
        text = getattr(value, "__qualname__", "<")
        if "<" in text:
            raise Unshowable("anonymous function")
    else:
        seen = (*seen, id(value))

        def go(v):
            return show(v, root, depth + 1, seen)

        if cls is list:
            text = "[%s]" % ", ".join(map(go, value))
        elif cls is tuple:
            text = "(%s%s)" % (", ".join(map(go, value)), "," if len(value) == 1 else "")
        elif cls is dict:
            text = "{%s}" % ", ".join("%s: %s" % (go(k), go(v)) for k, v in value.items())
        elif cls in (set, frozenset):
            body = "{%s}" % ", ".join(sorted(map(go, value))) if value else ""
            text = "%s(%s)" % (cls.__name__, body) if cls is frozenset or not value else body
        elif isinstance(value, tuple) and hasattr(cls, "_fields"):
            text = "%s(%s)" % (cls.__name__, ", ".join(
                "%s=%s" % (k, go(v)) for k, v in zip(cls._fields, value)))
        elif _is_project_type(cls, root) and not isinstance(value, (
                BaseException, list, dict, set, str, int, float, bytes, tuple)):
            if dataclasses.is_dataclass(value):
                fields = [(f.name, getattr(value, f.name, None)) for f in dataclasses.fields(value)]
            elif hasattr(value, "__dict__") and not hasattr(cls, "__slots__"):
                fields = list(vars(value).items())
            else:
                raise Unshowable(cls.__name__)
            text = "%s(%s)" % (cls.__name__, ", ".join("%s=%s" % (k, go(v)) for k, v in fields))
        else:
            raise Unshowable(cls.__name__)
    if len(text) > MAX_CHARS:
        raise Unshowable("too long to read")
    return text


def project_type(value, root):
    return _is_project_type(type(value), root)
