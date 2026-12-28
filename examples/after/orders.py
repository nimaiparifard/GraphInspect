from auth import authenticate
from database import sum_prices


def total(items, token):
    return sum_prices(items) if authenticate(token) else 0
