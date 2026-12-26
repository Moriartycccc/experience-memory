"""Project-specific environment variables, including the original v0.6 names."""
import os


def setting(name):
    return os.environ.get("EXPERIENCE_MEMORY_" + name, os.environ.get("MEMORY_CORE_" + name))
