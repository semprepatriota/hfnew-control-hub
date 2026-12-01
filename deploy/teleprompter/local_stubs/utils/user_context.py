from contextvars import ContextVar

_current = ContextVar("current_user", default=None)

def set_current_user(context):
    return _current.set(context)

def reset_current_user(token):
    _current.reset(token)

def get_current_user_context():
    return _current.get()
