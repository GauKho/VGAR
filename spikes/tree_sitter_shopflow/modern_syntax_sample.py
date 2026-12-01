"""Newer Python syntax (3.8-3.12) to check both tree-sitter-python grammars on."""
from dataclasses import dataclass

type Pair[T] = tuple[T, T]


class Box[T]:
    def get[U](self, default: U) -> T | U:
        return default


def first[T: (int, str)](items: list[T], /, *, strict: bool = False) -> T:
    if (n := len(items)) == 0:
        raise ValueError(f"{n=} empty {items[0]!r:>10}")
    return items[0]


@dataclass(frozen=True)
class Point:
    x: int
    y: int


def where(cmd):
    match cmd:
        case Point(x=0, y=0):
            return "origin"
        case {"x": x, **rest} if x > 0:
            return f"dict {rest}"
        case [1, *others] | (2, *others):
            return others
        case str() as s:
            return s
        case _:
            return None


async def run(tasks):
    try:
        async with tasks as group:
            async for t in group:
                yield await t
    except* (ValueError, TypeError) as eg:
        print(f"{'nested ' + f'{eg!s}'}")


lambda_ = lambda *a, **k: (a, k)
print(*[x for x in range(3) if x], sep="")
global_value: dict[str, "Point"] = {}
