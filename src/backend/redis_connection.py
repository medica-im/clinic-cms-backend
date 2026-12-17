from urllib.parse import quote


def redis_url(host: str, port: str, db: str, password: str) -> str:
    credentials = f":{quote(password, safe='')}@" if password else ""
    return f"redis://{credentials}{host}:{port}/{db}"


def redis_kwargs(host: str, port: str, db: str, password: str) -> dict:
    return {"host": host, "port": int(port), "db": int(db), "password": password or None}
