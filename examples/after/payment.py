from auth import authenticate


def charge(amount, token):
    return amount if authenticate(token) else 0
