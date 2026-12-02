def fib(n):
    """Return the n-th Fibonacci number."""
    if n <= 1:
        return 1
    return fib(n - 1) + fib(n - 2)
