from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import scoped_session, sessionmaker


def make_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured for MySQL (InnoDB/utf8mb4) or SQLite fallback."""
    engine_kwargs = {"future": True}
    connect_args = {}

    if database_url.startswith("mysql"):
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["pool_recycle"] = 1800
        if "pymysql" in database_url:
            connect_args["charset"] = "utf8mb4"
    elif database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(database_url, connect_args=connect_args, **engine_kwargs)

    if database_url.startswith("mysql"):
        @event.listens_for(engine, "connect")
        def _configure_mysql_session(dbapi_conn, _conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("SET SESSION sql_mode = 'STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")
            cursor.execute("SET time_zone = '+00:00'")
            cursor.close()
    elif database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def make_session_factory(engine: Engine):
    return scoped_session(
        sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    )
