import requests
import time
import random
from typing import List, Dict, Optional
from logger_config import get_logger

logger = get_logger("quotes_api")

# ZenQuotes API
ZEN_QUOTES_URL = "https://zenquotes.io/api/quotes/"

# Retry configuration
MAX_RETRIES = 3
BACKOFF_FACTOR = 2  # exponential backoff multiplier
INITIAL_DELAY = 1  # seconds


# Exceptions that are considered transient and safe to retry
TRANSIENT_EXCEPTIONS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.TooManyRedirects,
    requests.exceptions.HTTPError,
    requests.exceptions.RequestException,
)


def fetch_quotes(timeout: int = 10, limit: int = 20) -> list[dict]:
    """
    Fetch motivational quotes from the ZenQuotes API with manual retry for transient errors.

    This function retries only for network/transient issues, while
    fatal errors (malformed JSON or no valid quotes) fail immediately.

    Args:
        timeout (int, optional): Max seconds to wait for API response. Defaults to 10.
        limit (int, optional): Max number of quotes to return. Defaults to 20.

    Returns:
        list[dict]: List of validated quote dictionaries.

    Raises:
        ValueError: If API returns malformed JSON or no valid quotes.
        requests.exceptions.RequestException: If all retry attempts fail due to network issues.
    """
    logger.info(f"Starting fetch from ZenQuotes API (limit={limit}, timeout={timeout}s).")
    delay = INITIAL_DELAY

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # -----------------------------
            # API request
            # -----------------------------
            resp = requests.get(ZEN_QUOTES_URL, timeout=timeout)
            resp.raise_for_status()  # Raises HTTPError for 4xx/5xx
            logger.debug(f"ZenQuotes API responded with status code {resp.status_code}.")

            # -----------------------------
            # Parse JSON response
            # -----------------------------
            try:
                data = resp.json()
                logger.debug("ZenQuotes API response parsed successfully.")
            except ValueError as exc:
                # Fatal: malformed JSON, do not retry
                logger.error("Malformed JSON response from ZenQuotes API.", exc_info=True)
                raise ValueError("Malformed JSON received from ZenQuotes API.") from exc

            # -----------------------------
            # Validate and normalize quotes
            # -----------------------------
            quotes_list = []
            for item in data[:limit]:
                if "q" in item and "a" in item:
                    quotes_list.append({
                        "quote": item["q"].strip(),
                        "author": item.get("a", "Unknown").strip(),
                    })
                else:
                    logger.warning(f"Skipping malformed quote entry: {item}")

            if not quotes_list:
                # Fatal: no valid quotes, do not retry
                logger.error("ZenQuotes API returned no valid quotes.")
                raise ValueError("ZenQuotes API returned no valid quotes.")

            logger.info(f"Successfully fetched {len(quotes_list)} quote(s) from ZenQuotes API.")
            return quotes_list

        except TRANSIENT_EXCEPTIONS as exc:
            # Retry only transient errors
            if attempt == MAX_RETRIES:
                logger.error("All retries failed due to network errors.", exc_info=True)
                raise
            else:
                logger.warning(
                    "Attempt %d failed due to network error: %s. Retrying in %s seconds...",
                    attempt, str(exc), delay
                )
                time.sleep(delay)
                delay *= BACKOFF_FACTOR


def get_random_quote(quotes_list: Optional[List[Dict]]) -> Dict:
    """
    Select and return a random quote from a list of quotes.

    This function chooses one quote at random from a validated list
    of quote dictionaries. Each dictionary must contain 'quote' and 'author'.

    Args:
        quotes_list (Optional[List[Dict]]): List of quote dictionaries in the format:
            [{"quote": "...", "author": "..."}, ...]

    Returns:
        Dict: A randomly selected quote dictionary with keys 'quote' and 'author'.

    Raises:
        ValueError: If the input list is empty or None.

    Logging:
        - DEBUG: Start of random quote selection.
        - INFO: Successfully selected quote.
        - ERROR: If quotes list is empty or None.
    """
    logger.debug("Attempting to select a random quote.")

    # -----------------------------
    # Validate input
    # -----------------------------
    if not quotes_list:
        logger.error("Cannot select a random quote from an empty or None list.")
        raise ValueError("Quotes list cannot be empty or None.")

    # -----------------------------
    # Randomly select a quote
    # -----------------------------
    selected_quote = random.choice(quotes_list)

    # -----------------------------
    # Log successful selection
    # -----------------------------
    logger.info(
        "Random quote selected by author='%s'.",
        selected_quote.get("author", "Unknown")
    )

    return selected_quote