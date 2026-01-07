# main.py
from datetime import datetime
from logger_config import get_logger
import db_helpers
import quotes_api
import email_helpers
from config import users_from_database

logger = get_logger("main")

# -----------------------------
# CONFIGURATION
# -----------------------------

# Flag to control whether to setup users manually
MANUAL_USER_SETUP = False  # Set True only when adding new users

# -----------------------------
# FUNCTIONS
# -----------------------------
def setup_users():
    """
    Initialize the database and manually add users from `users_from_database`.

    Only run this when you need to populate or refresh the database manually.
    """
    logger.info("Starting user setup...")

    try:
        # Initialize database tables
        db_helpers.init_db()
        logger.info("Database initialized successfully.")

        # Add users from configuration
        for user in users_from_database:
            db_helpers.add_user(
                user["email"],
                user["name"],
                user.get("subscription_status", "active"),
                user.get("email_frequency", "daily")
            )
            logger.info(f"User {user['email']} added successfully.")

        logger.info("All users added successfully.")

    except Exception as e:
        logger.exception(f"Error setting up users: {e}")
    else:
        logger.info("User setup completed successfully.")


def run_quote_dispatch():
    """
    Main workflow for fetching quotes and sending emails to subscribers.

    Steps:
        1. Fetch quotes from ZenQuotes API.
        2. Send emails to daily subscribers.
        3. Send emails to weekly subscribers.
        4. Send a summary report to the admin.
    """
    logger.info("=== Quote Dispatch Workflow Started ===")
    start_time = datetime.now()

    try:
        # Step 1: Fetch quotes
        quotes_list = quotes_api.fetch_quotes()
        if not quotes_list:
            logger.warning("No quotes fetched from ZenQuotes API. Skipping email dispatch.")
            return

        logger.info(f"Fetched {len(quotes_list)} quotes successfully from ZenQuotes API.")

        # Step 2: Send daily emails
        logger.info("Sending daily quotes...")
        email_helpers.send_emails_to_subscribers("daily", quotes_list)

        # Step 3: Send weekly emails
        logger.info("Sending weekly quotes...")
        email_helpers.send_emails_to_subscribers("weekly", quotes_list)

        # Step 4: Send summary email to admin
        logger.info("Sending summary email to admin...")
        email_helpers.send_summary_to_admin()

    except Exception as e:
        logger.exception(f"Unexpected error in quote dispatch workflow: {e}")
    finally:
        end_time = datetime.now()
        elapsed = (end_time - start_time).total_seconds()
        logger.info(f"=== Quote Dispatch Workflow Finished (Runtime: {elapsed:.2f}s) ===")


# -----------------------------
# ENTRY POINT
# -----------------------------
if __name__ == "__main__":
    app_start_time = datetime.now()
    logger.info(f"MindFuel App started at {app_start_time.strftime('%Y-%m-%d %H:%M:%S')}")

    # Optional manual user setup
    if MANUAL_USER_SETUP:
        setup_users()

    # Run the quote fetching and emailing workflow
    run_quote_dispatch()

    app_end_time = datetime.now()
    total_runtime = (app_end_time - app_start_time).total_seconds()
    logger.info(f"MindFuel App finished at {app_end_time.strftime('%Y-%m-%d %H:%M:%S')} "
                f"(Total Runtime: {total_runtime:.2f}s)")
