# `fib_recursive` from TheAlgorithms/Python, maths/fibonacci.py, copied verbatim (the rest of that
# file is left out: it imports numpy). https://github.com/TheAlgorithms/Python
# Copyright (c) 2016-2022 TheAlgorithms and contributors. MIT License.


def fib_recursive(n: int) -> list[int]:
    """
    Calculates the first n (0-indexed) Fibonacci numbers using recursion
    >>> fib_recursive(0)
    [0]
    >>> fib_recursive(1)
    [0, 1]
    >>> fib_recursive(5)
    [0, 1, 1, 2, 3, 5]
    >>> fib_recursive(10)
    [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55]
    >>> fib_recursive(-1)
    Traceback (most recent call last):
        ...
    ValueError: n is negative
    """

    def fib_recursive_term(i: int) -> int:
        """
        Calculates the i-th (0-indexed) Fibonacci number using recursion
        >>> fib_recursive_term(0)
        0
        >>> fib_recursive_term(1)
        1
        >>> fib_recursive_term(5)
        5
        >>> fib_recursive_term(10)
        55
        >>> fib_recursive_term(-1)
        Traceback (most recent call last):
            ...
        ValueError: n is negative
        """
        if i < 0:
            raise ValueError("n is negative")
        if i < 2:
            return i
        return fib_recursive_term(i - 1) + fib_recursive_term(i - 2)

    if n < 0:
        raise ValueError("n is negative")
    return [fib_recursive_term(i) for i in range(n + 1)]
