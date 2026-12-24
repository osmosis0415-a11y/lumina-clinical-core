import os

from alembic import context

from lumina.db import Base, make_engine

engine = make_engine(os.environ["DATABASE_URL"])
with engine.connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
    conn.commit()
