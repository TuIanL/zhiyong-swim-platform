from alembic import context

# The isolated initializer holds the directory lock and supplies the only connection.
connection = context.config.attributes["connection"]
context.configure(connection=connection, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
