from contextlib import contextmanager
from typing import Generator, Optional, Tuple
import os
from dotenv import load_dotenv
from typing import List, Dict
import psycopg2
from psycopg2.extensions import connection as PGConnection
from logger_config import get_logger

# Initialize module-level logger
logger = get_logger(__name__)


# Load Environment Variables
load_dotenv()
PG_HOST = os.getenv("PG_HOST")
PG_PORT = os.getenv("PG_PORT")
PG_DB = os.getenv("PG_DB")
PG_USER = os.getenv("PG_USER")
PG_PASSWORD = os.getenv("PG_PASSWORD")

# Collect required variables to validate configuration early
_REQUIRED_VARS = {
    "PG_HOST": PG_HOST,
    "PG_PORT": PG_PORT,
    "PG_DB": PG_DB,
    "PG_USER": PG_USER,
    "PG_PASSWORD": PG_PASSWORD,
}

# Raise a clear error if any required DB variable is missing
_missing = [key for key, value in _REQUIRED_VARS.items() if not value]
if _missing:
    raise RuntimeError(
        f"Missing required database environment variables: {_missing}"
    )


# Database connection context manager
@contextmanager
def db_connection() -> Generator[PGConnection, None, None]:
    """Provide a managed PostgreSQL database connection.

    This context manager handles the full lifecycle of a PostgreSQL
    connection:
    - Opens the connection
    - Yields it to the caller
    - Commits the transaction on success
    - Rolls back the transaction on failure
    - Closes the connection in all cases

    Yields:
        psycopg2.extensions.connection: An active PostgreSQL connection.

    Raises:
        Exception: Re-raises any exception encountered inside the context
        after performing rollback and cleanup.
    """
    conn: Optional[PGConnection] = None

    try:
        # Create a new database connection using validated env variables
        conn = psycopg2.connect(
            host=PG_HOST,
            port=PG_PORT,
            dbname=PG_DB,
            user=PG_USER,
            password=PG_PASSWORD,
        )

        # Disable autocommit so we can explicitly control transactions
        conn.autocommit = False

        logger.debug(
            "PostgreSQL connection opened (db=%s host=%s port=%s)",
            PG_DB,
            PG_HOST,
            PG_PORT,
        )

        # Yield the connection to the caller's `with` block
        yield conn

        # Commit only if no exception occurred
        conn.commit()
        logger.debug("Transaction committed successfully.")

    except Exception:
        # Roll back the transaction if anything goes wrong
        if conn:
            conn.rollback()
            logger.exception("Transaction rolled back due to an error.")
        # Re-raise to make the failure visible to calling code
        raise

    finally:
        # Always close the connection to avoid leaks
        if conn:
            conn.close()
            logger.debug("Database connection closed.")

# -------------------------------------------------------------------
# Schema initialization
# -------------------------------------------------------------------

def init_db() -> None:
    """Initialize the database schema.

    Creates required tables (`users` and `email_logs`) if they do not
    already exist. The operation is executed within a single transaction,
    ensuring atomicity.
    """

    create_users_table = """
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        email VARCHAR(255) UNIQUE NOT NULL,
        name VARCHAR(100),
        subscription_status VARCHAR(10) NOT NULL DEFAULT 'active',
        email_frequency VARCHAR(10) NOT NULL DEFAULT 'daily',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_email_received_at TIMESTAMP
    );
    """

    create_email_logs_table = """
    CREATE TABLE IF NOT EXISTS email_logs (
        id SERIAL PRIMARY KEY,
        user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
        email VARCHAR(255),
        status VARCHAR(20),
        error TEXT,
        attempt INT,
        sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """

    # Use a single managed transaction for schema creation
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(create_users_table)
            logger.info("Table 'users' ensured.")

            cur.execute(create_email_logs_table)
            logger.info("Table 'email_logs' ensured.")

    logger.info("Database initialization completed successfully.")

# -------------------------------------------------------------------
# User operations
# -------------------------------------------------------------------

def add_user(
    email: str,
    name: str,
    subscription_status: str = "active",
    email_frequency: str = "daily",
) -> Optional[int]:
    """Add a new user to the database.

    Inserts a new user into the `users` table. If a user with the same
    email already exists, the operation is ignored.

    Args:
        email (str): User's unique email address.
        name (str): User's full name.
        subscription_status (str): Subscription status
            (e.g., "active" or "inactive").
        email_frequency (str): Email frequency
            (e.g., "daily" or "weekly").

    Returns:
        Optional[int]: The newly created user's ID, or None if the user
        already exists.
    """

    insert_user_sql = """
    INSERT INTO users (email, name, subscription_status, email_frequency)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (email) DO NOTHING
    RETURNING id;
    """

    # Execute insert inside a managed transaction
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                insert_user_sql,
                (email, name, subscription_status, email_frequency),
            )

            # Fetch the returned ID (None if ON CONFLICT triggered)
            row = cur.fetchone()
            if row:
                user_id = row[0]
                logger.info("User created (email=%s id=%s)", email, user_id)
                return user_id

            logger.info("User already exists (email=%s)", email)
            return None


# -----------------------------
# Constants for allowed frequencies
# -----------------------------
# Using constants avoids typos and makes future changes easier
FREQUENCY_DAILY = "daily"
FREQUENCY_WEEKLY = "weekly"
ALLOWED_FREQUENCIES = {FREQUENCY_DAILY, FREQUENCY_WEEKLY}


def get_eligible_subscribers(frequency: str) -> List[Dict]:
    """
    Fetch active users eligible to receive emails for a given frequency.

    Eligibility criteria:
        - subscription_status = 'active'
        - email_frequency matches the provided frequency
        - last_email_received_at is NULL or older than the required interval

    Args:
        frequency (str): Email frequency. Allowed values are "daily" or "weekly".

    Returns:
        List[Dict]: List of eligible users represented as dictionaries.

    Raises:
        ValueError: If frequency is not valid.
        Exception: Database or query execution errors.
    """

    # -----------------------------
    # Validate frequency input
    # -----------------------------
    # Ensure the function is called with a valid frequency; fail fast otherwise
    if frequency not in ALLOWED_FREQUENCIES:
        raise ValueError(f"Invalid frequency '{frequency}'. Must be 'daily' or 'weekly'.")

    # Determine the interval to check last email sent based on frequency
    interval = "1 day" if frequency == FREQUENCY_DAILY else "7 days"

    # -----------------------------
    # Define SQL query
    # -----------------------------
    # The query selects users who are:
    # - Active
    # - Matching the requested email frequency
    # - Either have never received an email or the last email was sent before the interval
    sql = """
    SELECT *
    FROM users
    WHERE subscription_status = 'active'
      AND email_frequency = %s
      AND (
            last_email_received_at IS NULL
            OR last_email_received_at <= NOW() - INTERVAL %s
          );
    """

    # -----------------------------
    # Execute query using managed database connection
    # -----------------------------
    # Using the db_connection context manager ensures:
    # - Automatic commit/rollback
    # - Connection closure
    with db_connection() as conn:
        with conn.cursor() as cur:
            # Execute the query safely using parameter binding to prevent SQL injection
            cur.execute(sql, (frequency, interval))

            # Fetch all matching rows
            rows = cur.fetchall()

            # Extract column names from cursor metadata
            columns = [desc[0] for desc in cur.description]

            # Convert each row tuple into a dictionary for easy access
            users = [dict(zip(columns, row)) for row in rows]

            # Log the number of eligible subscribers found
            logger.info(
                "Fetched %d eligible subscriber(s) for frequency='%s'.",
                len(users),
                frequency
            )

            # Return the list of eligible users
            return users



def update_last_sent(user_id: int) -> None:
    """
    Update the 'last_email_received_at' timestamp for a user.

    Args:
        user_id (int): ID of the user to update.

    Raises:
        Exception: Database or SQL execution errors.
    """
    
    # SQL statement to update last email timestamp
    sql = """
    UPDATE users
    SET last_email_received_at = CURRENT_TIMESTAMP
    WHERE id = %s;
    """

    # Execute update inside a managed transaction
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (user_id,))
            # Log success with structured logging
            logger.info("Updated last_email_received_at for user_id=%s", user_id)


def log_email(
    user_id: int,
    email: str,
    status: str,
    error: Optional[str] = None,
    attempt: int = 1
) -> int:
    """
    Log the result of an email delivery attempt.

    Args:
        user_id (int): User ID associated with the email.
        email (str): Recipient email address.
        status (str): Email delivery status ("success" or "failed").
        error (Optional[str], optional): Error message if failed. Defaults to None.
        attempt (int, optional): Attempt number. Defaults to 1.

    Returns:
        int: ID of the created email_logs record.

    Raises:
        Exception: Database or SQL execution errors.
    """
    # -----------------------------
    # SQL insert statement for logging email attempts
    # -----------------------------
    sql = """
    INSERT INTO email_logs (user_id, email, status, error, attempt)
    VALUES (%s, %s, %s, %s, %s)
    RETURNING id;
    """

    # -----------------------------
    # Execute insert inside a managed transaction
    # -----------------------------
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (user_id, email, status, error, attempt))
            log_id = cur.fetchone()[0]

            # Log the creation of the email log with structured info
            logger.info(
                "Email log created: log_id=%s, email=%s, status=%s, attempt=%s",
                log_id, email, status, attempt
            )
            return log_id


def get_logs_for_date(date_str: str) -> List[Dict]:
    """
    Retrieve all email logs sent on a specific date as a list of dictionaries.

    Args:
        date_str (str): Target date in 'YYYY-MM-DD' format.

    Returns:
        List[Dict]: List of email log records represented as dictionaries.

    Raises:
        Exception: Database or SQL execution errors.
    """
    # -----------------------------
    # SQL query: select all logs for the given date
    # -----------------------------
    sql = """
    SELECT *
    FROM email_logs
    WHERE sent_at::date = %s::date;
    """

    # -----------------------------
    # Execute query inside a managed database connection
    # -----------------------------
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (date_str,))
            rows = cur.fetchall()

            # Extract column names from cursor metadata
            columns = [desc[0] for desc in cur.description]

            # Convert each row tuple to a dictionary
            logs = [dict(zip(columns, row)) for row in rows]

            # Log number of retrieved logs for auditing purposes
            logger.info("Retrieved %d email log(s) for date %s", len(logs), date_str)
            return logs

