from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from app import models  # noqa: F401  (registers every table)
from app.core.config import get_settings
from app.db.base import Base

if context.config.config_file_name:
    # keep the application's own loggers alive when migrations run in the same process
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

# Migrations run as the table owner, never as the API's role.
url = get_settings().migration_database_url

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif (given := context.config.attributes.get("connection")) is not None:
    # a test passes its own connection (tests/test_migrations.py)
    context.configure(connection=given, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
