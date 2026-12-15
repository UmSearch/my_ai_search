from enum import Enum

class Status(Enum):
    pending = 'pending'
    sent = 'sent'
    failed = 'failed'


class Role(Enum):
    user = 'user'
    assistant = 'assistant'


class UserRole(Enum):
    admin = 'admin'
    user = 'user'
    it = 'it'

    @classmethod
    def _missing_(cls, value):
        # Поддержка старого клиента и уже выпущенных JWT.
        if value == "kassir":
            return cls.user
