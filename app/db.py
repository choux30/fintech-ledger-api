from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL, pool_pre_ping=True, connect_args={"options": "-c timezone=UTC"}
)
Session = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with Session() as db:
        yield db  # Closing an uncommitted session rolls back failed operations.
