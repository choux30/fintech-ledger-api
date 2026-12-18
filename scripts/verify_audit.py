import json

from app.db import Session
from app.services.audit import verify

if __name__ == "__main__":
    with Session() as db:
        report = verify(db)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["valid"] else 1)
