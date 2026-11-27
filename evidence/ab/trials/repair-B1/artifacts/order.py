def calculate_total(prices: list[float], discount_percent: float) -> float:
    if discount_percent < 0 or discount_percent > 100:
        raise ValueError("Discount percent must be between 0 and 100")
    total = sum(prices)
    discount = total * (discount_percent / 100)
    return total - discount