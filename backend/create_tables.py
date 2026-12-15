from sqlalchemy import text

from database import engine, Base
import models

with engine.begin() as connection:
    Base.metadata.create_all(bind=connection)
    connection.execute(text("""
        ALTER TABLE users ADD COLUMN IF NOT EXISTS friend_code TEXT
            DEFAULT upper(left(replace(gen_random_uuid()::text, '-', ''), 12)) NOT NULL UNIQUE
    """))
    connection.execute(text("""
        ALTER TABLE media_displays
            ADD COLUMN IF NOT EXISTS selection_mode TEXT,
            ADD COLUMN IF NOT EXISTS focused_genre TEXT,
            ADD COLUMN IF NOT EXISTS feedback TEXT
    """))
    connection.execute(text("""
        ALTER TABLE latest_feedback
            ADD COLUMN IF NOT EXISTS display_id INTEGER
                REFERENCES media_displays(id) ON DELETE SET NULL
    """))

print("Tables are up to date")
