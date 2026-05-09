-- arty-cos / postgres / init.sql
-- Выполняется ОДИН РАЗ при первом старте Postgres (когда volume пустой).
-- Создаёт две БД: paperclip (для Paperclip) и cos (для нашего бота).
-- Базовая БД 'cos' создаётся автоматически из POSTGRES_DB.

CREATE DATABASE paperclip
    WITH OWNER = cos
         ENCODING = 'UTF8'
         LC_COLLATE = 'en_US.utf8'
         LC_CTYPE = 'en_US.utf8'
         TEMPLATE = template0;

-- Полезные расширения для cos (понадобятся в Фазе 2)
\c cos
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- То же для paperclip — pgvector может понадобиться, если будем хранить embeddings
\c paperclip
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
