def calc_commission(subtotal_pesewas: int, quantity: int, percent_bps: int, flat_pesewas: int) -> int:
    """Platform commission on the cylinder subtotal: percentage PLUS a flat fee per cylinder.

    percent_bps is in basis points (250 = 2.5%). All money is integer pesewas.
    The result is capped at the subtotal so a station is never charged more than it sells.
    """
    if subtotal_pesewas < 0 or quantity < 0 or percent_bps < 0 or flat_pesewas < 0:
        raise ValueError("Negative values are not allowed")
    percent_part = (subtotal_pesewas * percent_bps + 5000) // 10000  # round half up
    flat_part = flat_pesewas * quantity
    return min(percent_part + flat_part, subtotal_pesewas)
