import psycopg2
from psycopg2 import pool, extensions
import logging
import os
import configparser
import threading
from logging.handlers import RotatingFileHandler
from typing import Any, List, Optional, Union, Tuple
from dotenv import load_dotenv

# Загрузка переменных окружения из .env
load_dotenv()

# Кастомное исключение для ошибок БД
class DatabaseError(Exception):
    """Базовое исключение для ошибок базы данных."""
    pass

# Настройка Логгирования
log_dir = os.path.dirname(os.path.abspath(__file__))
log_file = os.path.join(log_dir, "teragispulse.log")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        RotatingFileHandler(log_file, maxBytes=10*1024*1024, backupCount=1, encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

# Загрузка Конфигурации БД
config = configparser.ConfigParser()
config_path = os.path.join(log_dir, 'config.ini')

if not os.path.exists(config_path):
    logger.error(f"[DBConnect] Configuration file not found: {config_path}")

config.read(config_path, encoding='utf-8-sig')

# Пул соединений и замок
_pool: Optional[pool.ThreadedConnectionPool] = None
_pool_lock = threading.Lock()

def _get_pool() -> Optional[pool.ThreadedConnectionPool]:
    global _pool
    if _pool is not None:
        return _pool
        
    with _pool_lock:
        if _pool is not None:
            return _pool
            
        DB_SECTION = 'postgresql'
        if DB_SECTION not in config:
            logger.error("[DBConnect] Configuration error: [%s] section not found in config.ini.", DB_SECTION)
            return None
            
        # Параметры теперь берутся в приоритете из .env
        dbname = os.getenv('DB_NAME', config.get(DB_SECTION, 'database', fallback=None))
        user = os.getenv('DB_USER', config.get(DB_SECTION, 'user', fallback=None))
        password = os.getenv('DB_PASS', config.get(DB_SECTION, 'password', fallback=None))
        host = os.getenv('DB_HOST', config.get(DB_SECTION, 'host', fallback=None))
        port = os.getenv('DB_PORT', config.get(DB_SECTION, 'port', fallback=None))

        try:
            _pool = pool.ThreadedConnectionPool(
                minconn=2,
                maxconn=10,
                dbname=dbname,
                user=user,
                password=password,
                host=host,
                port=port,
                connect_timeout=5,
                options='-c statement_timeout=10000'
            )
            return _pool
        except Exception as e:
            logger.error(f"[DBConnect]: ошибка создания пула: {e}")
            return None

def _reset_pool(target_pool: Optional[pool.ThreadedConnectionPool] = None) -> None:
    """Безопасно сбрасывает глобальный пул и закрывает его соединения."""
    global _pool
    pool_to_close: Optional[pool.ThreadedConnectionPool] = None
    with _pool_lock:
        if target_pool is None or _pool is target_pool:
            pool_to_close = _pool
            _pool = None
    if pool_to_close is not None:
        try:
            pool_to_close.closeall()
        except Exception as ex:
            logger.debug(f"[DBConnect] Ошибка при закрытии старого пула: {ex}")

def close_db_pool() -> None:
    _reset_pool()
    logger.info("[DBConnect]: Пул соединений успешно закрыт.")

def execute_query(query: str, params: Optional[Union[Tuple[Any, ...], List[Any]]] = None) -> List[Any]:
    """
    Выполняет SQL запрос и возвращает результат.
    Для SELECT возвращает список строк, для INSERT/UPDATE возвращает пустой список.
    В случае ошибки выбрасывает DatabaseError.
    """
    p = _get_pool()
    if p is None:
        raise DatabaseError("Не удалось инициализировать пул соединений")

    conn = None
    pool_broken = False
    try:
        try:
            conn = p.getconn()
            if conn.closed != 0:
                raise psycopg2.OperationalError("Connection is closed")
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            logger.warning("[DBConnect]: Пул соединений невалиден, пытаюсь пересоздать...")
            if conn is not None:
                try:
                    p.putconn(conn, close=True)
                except Exception:
                    pass
                conn = None

            _reset_pool(p)

            p = _get_pool()
            if p is None:
                raise DatabaseError("Не удалось пересоздать пул соединений")
            conn = p.getconn()
            if conn.closed != 0:
                raise psycopg2.OperationalError("Reopened connection is closed")

        conn.autocommit = True
        with conn.cursor() as cursor:
            cursor.execute(query, params)

            # Если запрос возвращает данные (SELECT, RETURNING)
            if cursor.description:
                result = cursor.fetchall()
            else:
                result = []

            return result

    except Exception as e:
        logger.error("[DBConnect] Database query error: %s", e)
        err_lower = str(e).lower()
        # Если ошибка связана с потерей соединения, помечаем пул к пересозданию
        if isinstance(e, (psycopg2.OperationalError, psycopg2.InterfaceError)) or any(
            kw in err_lower for kw in ("connection", "timeout", "shutting down", "ssl", "closed")
        ):
            pool_broken = True
        raise DatabaseError(f"Ошибка выполнения запроса: {e}") from e
    finally:
        if conn is not None and p is not None:
            try:
                if not pool_broken and conn.closed == 0:
                    try:
                        conn.autocommit = False
                    except Exception:
                        pass
                    p.putconn(conn)
                else:
                    p.putconn(conn, close=True)
            except Exception as ex:
                logger.error(f"[DBConnect] Ошибка возврата соединения в пул: {ex}")
        if pool_broken and p is not None:
            _reset_pool(p)