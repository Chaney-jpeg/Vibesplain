from .users import UserStore


def authenticate(email: str, password: str, users: UserStore):
    user = users.find_by_email(email)
    if user is None or not user.verify_password(password):
        return None
    return user


def login(email: str, password: str, users: UserStore):
    return authenticate(email, password, users)
