import os
import time
import smtplib
from email.message import EmailMessage
from datetime import date
from dotenv import load_dotenv
from logger_config import get_logger
import db_helpers
import quotes_api


logger = get_logger("email_helpers")

# Retry settings
EMAIL_MAX_RETRIES = 3
EMAIL_RETRY_BASE_SECONDS = 2

# Load Environment Variables
load_dotenv()
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL")
FROM_EMAIL = os.getenv("FROM_EMAIL")

# Collect required variables to validate configuration early
_REQUIRED_VARS = {
    "SMTP_HOST": SMTP_HOST,
    "SMTP_PORT": SMTP_PORT,
    "SMTP_USER": SMTP_USER,
    "SMTP_PASSWORD": SMTP_PASSWORD,
    "ADMIN_EMAIL": ADMIN_EMAIL,
    "FROM_EMAIL": FROM_EMAIL
}

# Raise a clear error if any required SMTP variable is missing
_missing = [key for key, value in _REQUIRED_VARS.items() if not value]
if _missing:
    raise RuntimeError(
        f"Missing required SMTP environment variables: {_missing}"
    )

# -----------------------------
# Helper function to send emails
# -----------------------------
def _send_smtp_message(msg: EmailMessage):
    """Send an email message via SMTP with proper connection handling.

    Args:
        msg (EmailMessage): The email message object to send.

    Raises:
        Exception: Any SMTP-related exception will propagate after logging.
    """
    try:
        # Use context manager to auto-close the connection
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as smtp:
            smtp.connect(SMTP_HOST, SMTP_PORT)  # Ensure connection
            smtp.ehlo()  # Identify to server

            # Upgrade to TLS if needed
            if SMTP_PORT == 587:
                smtp.starttls()
                smtp.ehlo()  # Re-identify after TLS

            smtp.login(SMTP_USER, SMTP_PASSWORD)  # Login
            smtp.send_message(msg)  # Send the email
            logger.info(f"Email sent successfully to {msg['To']}")

    except Exception as e:
        logger.exception(f"SMTP error while sending email to {msg['To']}: {e}")
        raise


# -----------------------------
# Build email message
# -----------------------------
def build_message(to_email: str, name: str, quote: dict) -> EmailMessage:
    """Construct a personalized motivational email.

    Args:
        to_email (str): Recipient email address.
        name (str): Recipient's name.
        quote (dict): Dictionary with 'quote' and 'author'.

    Returns:
        EmailMessage: Fully constructed email message.
    """
    quote_text = quote.get("quote", "[No quote available]")
    quote_author = quote.get("author", "Unknown")

    greeting = f"Hi {name.strip()}," if name and name.strip() else "Hello,"
    body = f"""{greeting}

Here is your quote for today:

"{quote_text}"

— {quote_author}

Have a great day!
MindFuel Team
"""
    msg = EmailMessage()
    msg["Subject"] = "Your Daily MindFuel Quote"
    msg["From"] = FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(body)

    logger.debug(f"Email message built for {to_email}: '{quote_text[:30]}...'")
    return msg


# -----------------------------
# Send email to a single user with retries
# -----------------------------
def send_email_with_retries(user: dict, quote: dict) -> bool:
    """Send a motivational email to a user with retry logic for transient errors.

    Args:
        user (dict): User dictionary containing 'id', 'email', 'name'.
        quote (dict): Quote dictionary containing 'quote' and 'author'.

    Returns:
        bool: True if email sent successfully, False otherwise.
    """
    user_id = user.get("id")
    to_email = user.get("email")
    name = user.get("name", "")

    attempt = 0
    last_error = None
    final_status = "failed"

    while attempt < EMAIL_MAX_RETRIES:
        attempt += 1
        try:
            msg = build_message(to_email, name, quote)
            _send_smtp_message(msg)
            final_status = "sent"
            last_error = None
            break  # Success, exit retry loop

        except smtplib.SMTPAuthenticationError:
            last_error = "SMTP authentication failed"
            logger.error(f"FATAL: {last_error}")
            break

        except smtplib.SMTPRecipientsRefused:
            last_error = f"Recipient {to_email} refused"
            logger.error(f"FATAL: {last_error}")
            break

        except (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected) as e:
            last_error = f"Transient SMTP error: {e}"
            logger.warning(f"Retryable SMTP error on attempt {attempt}: {last_error}")

        except Exception as e:
            last_error = f"Unexpected error: {e}"
            logger.error(f"Error sending email to {to_email} (attempt {attempt}): {e}")

        # Retry with exponential backoff
        if attempt < EMAIL_MAX_RETRIES:
            sleep_seconds = EMAIL_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
            logger.info(f"Retrying in {sleep_seconds:.1f}s...")
            time.sleep(sleep_seconds)

    # Log final status to database
    db_helpers.log_email(user_id, to_email, status=final_status, error=last_error, attempt=attempt)
    if final_status == "failed":
        logger.error(f"All attempts failed for {to_email}. Last error: {last_error}")
        return False
    return True


# -----------------------------
# Send emails to subscribers (daily or weekly)
# -----------------------------
def send_emails_to_subscribers(frequency: str, quotes_list: list) -> bool:
    """Send quotes to all eligible subscribers for a given frequency.

    Args:
        frequency (str): 'daily' or 'weekly'
        quotes_list (list): List of quote dictionaries.

    Returns:
        bool: True if at least one email sent successfully, False otherwise.
    """
    logger.info(f"Starting {frequency} email dispatch...")
    try:
        subscribers = db_helpers.get_eligible_subscribers(frequency)
        if not subscribers:
            logger.warning(f"No {frequency} subscribers found.")
            return False
    except Exception as e:
        logger.exception(f"Error fetching subscribers: {e}")
        return False

    success_count = 0
    for user in subscribers:
        try:
            quote = quotes_api.get_random_quote(quotes_list)
            if send_email_with_retries(user, quote):
                db_helpers.update_last_sent(user["id"])
                success_count += 1
        except Exception as e:
            logger.exception(f"Failed to send email to {user.get('email')}: {e}")

    logger.info(f"{frequency.capitalize()} email summary: {success_count}/{len(subscribers)} sent successfully.")
    return success_count > 0


# -----------------------------
# Send admin summary
# -----------------------------
def send_summary_to_admin() -> bool:
    """Send a summary report of email dispatches to the admin email."""
    today = date.today().isoformat()
    logger.info(f"Generating daily summary report for {today}...")

    try:
        logs = db_helpers.get_logs_for_date(today)
        total = len(logs)
        sent = sum(1 for l in logs if l["status"] == "sent")
        failed = total - sent
        success_rate = (sent / total * 100) if total else 0

        body = f"""
MindFuel Daily Report — {today}

Total Emails Attempted : {total}
Successfully Delivered  : {sent}
Failed Deliveries       : {failed}
Success Rate            : {success_rate:.2f}%

{'Action Recommended: Please review failed logs.' if failed else 'All emails delivered successfully.'}
"""
        msg = EmailMessage()
        msg["Subject"] = f"MindFuel Daily Summary — {today}"
        msg["From"] = FROM_EMAIL
        msg["To"] = ADMIN_EMAIL
        msg.set_content(body)

        _send_smtp_message(msg)
        return True
    except Exception as e:
        logger.exception(f"Failed to send summary email to admin: {e}")
        return False


# def build_message(to_email: str, name: str, quote: Dict) -> EmailMessage:
#     """
#     Build a personalized plain-text email containing a motivational quote.

#     Args:
#         to_email (str): Recipient's email address.
#         name (str): Recipient's name (optional).
#         quote (Dict): Quote dictionary with keys 'quote' and 'author'.

#     Returns:
#         EmailMessage: Fully constructed email ready to send.
#     """
#     # Extract quote content safely
#     quote_text = quote.get("quote", "[No quote available]").strip()
#     quote_author = quote.get("author", "Unknown").strip()

#     logger.debug(f"Building email message for '{to_email}' with quote: '{quote_text[:30]}...'")

#     # Construct greeting
#     greeting = f"Hi {name.strip()}," if name else "Hello,"

#     # Construct email body
#     body = f"""{greeting}

# Here is your quote for today:

# "{quote_text}"

# — {quote_author}

# Have a great day!
# MindFuel Team
# """

#     # Construct email object
#     msg = EmailMessage()
#     msg["Subject"] = "Your Daily MindFuel Quote"
#     msg["From"] = FROM_EMAIL
#     msg["To"] = to_email
#     msg.set_content(body)

#     logger.debug(f"Email message built successfully for {to_email}.")
#     return msg


# def _send_smtp_message(msg: EmailMessage) -> None:
#     """
#     Internal helper to connect to SMTP server and send an EmailMessage.

#     Args:
#         msg (EmailMessage): EmailMessage object to send.

#     Raises:
#         smtplib.SMTPException: For any SMTP-related errors.
#     """
#     with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as smtp:
#         smtp.ehlo()
#         if SMTP_PORT == 587:
#             smtp.starttls()
#             smtp.ehlo()
#         smtp.login(SMTP_USER, SMTP_PASSWORD)
#         smtp.send_message(msg)


# def send_email_with_retries(user: Dict, quote: Dict) -> bool:
#     """
#     Send a motivational email to a user with retry logic and exponential backoff.

#     Args:
#         user (Dict): User record with 'id', 'email', 'name'.
#         quote (Dict): Quote dictionary with keys 'quote' and 'author'.

#     Returns:
#         bool: True if email sent successfully, False otherwise.
#     """
#     user_id = user.get("id")
#     to_email = user.get("email")
#     name = user.get("name", "")
#     attempt = 0
#     last_error: Optional[str] = None
#     final_status = "failed"

#     logger.info(f"Preparing to send email to '{to_email}' (User ID: {user_id}).")

#     while attempt < EMAIL_MAX_RETRIES:
#         attempt += 1
#         logger.debug(f"Attempt {attempt}/{EMAIL_MAX_RETRIES} to send email to {to_email}.")

#         try:
#             msg = build_message(to_email, name, quote)
#             _send_smtp_message(msg)
#             logger.info(f"Email sent successfully to {to_email} (Attempt {attempt}).")
#             final_status = "sent"
#             last_error = None
#             break

#         except smtplib.SMTPAuthenticationError:
#             last_error = "SMTP authentication failed."
#             logger.error(f"FATAL: {last_error} (Attempt {attempt})", exc_info=True)
#             break

#         except smtplib.SMTPRecipientsRefused:
#             last_error = f"Recipient address {to_email} refused."
#             logger.error(f"FATAL: {last_error} (Attempt {attempt})", exc_info=True)
#             break

#         except (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected) as e:
#             last_error = f"Transient SMTP error: {e}"
#             logger.warning(f"TRANSIENT: {last_error} (Attempt {attempt})")

#         except Exception as e:
#             last_error = f"Unexpected error: {e}"
#             logger.error(f"UNKNOWN: {last_error} (Attempt {attempt})", exc_info=True)

#         # Retry with exponential backoff
#         if attempt < EMAIL_MAX_RETRIES:
#             sleep_seconds = EMAIL_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
#             logger.warning(f"Retrying in {sleep_seconds:.1f}s due to error: {last_error}")
#             time.sleep(sleep_seconds)

#     # Log email attempt in database
#     db_helpers.log_email(user_id, to_email, status=final_status, error=last_error, attempt=attempt)

#     if final_status == "failed":
#         logger.error(f"FINAL FAILURE: All attempts failed for {to_email}. Last error: {last_error}")
#         return False

#     # Update last sent timestamp if successful
#     db_helpers.update_last_sent(user_id)
#     return True


# def send_emails_to_subscribers(frequency: str, quotes_list: List[Dict]) -> bool:
#     """
#     Send quotes to all subscribers based on email frequency.

#     Args:
#         frequency (str): 'daily' or 'weekly'.
#         quotes_list (List[Dict]): List of quotes fetched from the API.

#     Returns:
#         bool: True if at least one email sent successfully, False otherwise.
#     """
#     logger.info(f"Starting {frequency} email delivery process.")

#     try:
#         subscribers = db_helpers.get_eligible_subscribers(frequency)
#         if not subscribers:
#             logger.warning(f"No active {frequency} subscribers found.")
#             return False
#         logger.info(f"Found {len(subscribers)} eligible {frequency} subscribers.")
#     except Exception as e:
#         logger.exception(f"Error fetching {frequency} subscribers: {e}")
#         return False

#     success_count = 0

#     for user in subscribers:
#         try:
#             quote = quotes_api.get_random_quote(quotes_list)
#             if send_email_with_retries(user, quote):
#                 success_count += 1
#         except Exception as e:
#             logger.exception(f"Failed to send email to {user['email']}: {e}")

#     logger.info(f"{frequency.capitalize()} email summary: {success_count}/{len(subscribers)} sent successfully.")
#     return success_count > 0


# def send_summary_to_admin() -> bool:
#     """
#     Send a daily summary of email delivery results to the admin.

#     Returns:
#         bool: True if summary email sent successfully, False otherwise.
#     """
#     today = date.today().isoformat()
#     logger.info(f"Generating daily summary report for {today}.")

#     try:
#         logs = db_helpers.get_logs_for_date(today)
#         total = len(logs)
#         sent = sum(1 for l in logs if l["status"] == "sent")
#         failed = total - sent
#         success_rate = (sent / total * 100) if total > 0 else 0

#         logger.info(f"Fetched {total} log entries for {today}. Sent: {sent}, Failed: {failed}")

#         body = f"""
# ===================================
# MindFuel Daily Delivery Report
# ===================================

# Date: {today}

# Summary:
#     • Total Emails Attempted : {total}
#     • Successfully Delivered  : {sent}
#     • Failed Deliveries       : {failed}
#     • Success Rate            : {success_rate:.2f}%

# Report Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

# {'Action Recommended: Please review failed logs.' if failed else 'All emails delivered successfully.'}

# Check detailed logs in the application or the email_logs table.

# Kind Regards,
# MindFuel Automation System
# """

#         msg = EmailMessage()
#         msg["Subject"] = f"MindFuel Daily Summary Report — {today}"
#         msg["From"] = FROM_EMAIL
#         msg["To"] = ADMIN_EMAIL
#         msg.set_content(body)

#         _send_smtp_message(msg)
#         logger.info(f"Summary email successfully sent to admin {ADMIN_EMAIL}.")
#         return True

#     except Exception as e:
#         logger.exception(f"Failed to send summary email to admin {ADMIN_EMAIL}: {e}")
#         return False
