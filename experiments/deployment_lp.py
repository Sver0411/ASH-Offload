"""Primal/dual audited simplex for finite mixtures of whole replay policies."""
import numpy as np


def maximize(matrix, limits, utility):
    """Return the optimal weights for Ax <= b, x >= 0, or None if infeasible."""
    a, b, c = map(lambda x: np.asarray(x, dtype=float), (matrix, limits, utility))
    m, n = a.shape
    scale = np.maximum(1., np.maximum(abs(b), np.max(abs(a), axis=1)))
    a, b = a/scale[:, None], b/scale
    eps = 1e-10
    basic, free = list(range(n, n+m)), [*range(n), -1]
    tab = np.zeros((m+2, n+2))
    tab[:m, :n], tab[:m, n], tab[:m, -1] = a, -1, b
    tab[m, :n], tab[m+1, n] = -c, 1

    def pivot(row, col):
        p = tab[row, col]
        others = [r for r in range(m+2) if r != row]
        change = tab[others, col].copy()/p
        tab[others] -= change[:, None]*tab[row]
        tab[others, col] = -change
        tab[row] /= p
        tab[row, col] = 1/p
        basic[row], free[col] = free[col], basic[row]

    def optimize(objective):
        # Bland's rule avoids cycling even at degenerate zero-wire boundaries.
        for _ in range(10000):
            entering = [j for j in range(n+1) if tab[objective, j] < -eps and
                        (objective == m+1 or free[j] != -1)]
            if not entering:
                return True
            col = min(entering, key=free.__getitem__)
            leaving = [i for i in range(m) if tab[i, col] > eps]
            if not leaving:
                return False
            ratios = [(tab[i, -1]/tab[i, col], i) for i in leaving]
            limit = min(x for x, _ in ratios)
            row = min((i for x, i in ratios if x <= limit+eps), key=basic.__getitem__)
            pivot(row, col)
        raise ArithmeticError("Simplex exceeded pivot limit")

    row = int(np.argmin(b))
    if b[row] < -eps:
        pivot(row, n)
        if not optimize(m+1) or tab[m+1, -1] < -eps:
            return None
        if -1 in basic:
            row = basic.index(-1)
            cols = [j for j in range(n+1) if abs(tab[row, j]) > eps]
            if cols:
                pivot(row, min(cols, key=free.__getitem__))
    if not optimize(m):
        raise ArithmeticError("Unbounded deployment LP")
    x, y = np.zeros(n), np.zeros(m)
    for i, j in enumerate(basic):
        if 0 <= j < n:
            x[j] = tab[i, -1]
    for i, j in enumerate(free):
        if j >= n:
            y[j-n] = tab[m, i]
    assert (x >= -1e-8).all() and (a @ x <= b+1e-8).all()
    assert (y >= -1e-8).all() and (a.T @ y >= c-1e-8).all()
    assert abs(float(c @ x-b @ y)) < 1e-7
    return np.maximum(x, 0)


def mixture(points, budget, risk=None):
    """Columns are utility, terminal tail, device energy, bytes, error, coverage."""
    u, tail, energy, wire, error, coverage = np.asarray(points).T
    matrix, limits = [tail, energy, wire, np.ones(len(u)), -np.ones(len(u))], [*budget, 1, -1]
    if risk is not None:
        alpha, floor = risk
        matrix.extend([error-alpha*coverage, -coverage])
        limits.extend([0, -floor])
    return maximize(matrix, limits, u)
