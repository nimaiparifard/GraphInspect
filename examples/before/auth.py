from legacy import lookup


def authenticate(token):
    return lookup(token)
