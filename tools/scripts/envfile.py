"""Read settings from the project's .env file (git-ignored; copy .env.example). Box and server addresses live only there.

get(key) returns the value, or "" when the file or the key is missing or the file cannot be read. The file is read on
every call and the process environment is not consulted. Lines are KEY=VALUE; # starts a comment line; quotes are optional.
"""
import os

PATH = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))


def get(key, path=PATH):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            for line in fh:
                name, sep, value = line.strip().partition("=")
                if sep and name.strip() == key:
                    return value.strip().strip("\"'")
    except OSError:
        pass
    return ""
