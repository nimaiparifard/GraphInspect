from orders import total
from payment import charge


def checkout(items, token):
    return charge(total(items, token), token)
