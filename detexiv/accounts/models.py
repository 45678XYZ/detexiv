from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """An administrator.

    Identical to Django's default user for now. Detexiv has its own model from the first
    migration because replacing the default one later is difficult.
    """
