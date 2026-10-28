"""Tests only. Deployment always uses config.jupyter_settings."""
from .jupyter_settings import *  # noqa: F403

PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
