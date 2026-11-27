def calculate_total(prices: list[float], discount_percent: float) -> float:
    total = sum(prices)
    discount = total * (discount_percent / 100)
    return total - discount