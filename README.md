# MindFuel – Daily Motivational Quotes Email App

**MindFuel** is a Python-based application that fetches motivational quotes from the ZenQuotes API and sends them via email to subscribers daily or weekly. The system also logs all email activity and sends an administrative summary report.

---

## Table of Contents

- [Features](#features)  
- [Architecture](#architecture)  
- [Tech Stack](#tech-stack)  
- [Setup Instructions](#setup-instructions)  
  - [1. Clone the Repository](#1-clone-the-repository)  
  - [2. Create Python Virtual Environment](#2-create-python-virtual-environment)  
  - [3. Install Dependencies](#3-install-dependencies)  
  - [4. Configure Environment Variables](#4-configure-environment-variables)  
  - [5. Initialize Database](#5-initialize-database)  
  - [6. Run the Application](#6-run-the-application)  
- [Directory Structure](#directory-structure)  
- [Logging](#logging)  
- [License](#license)  

---

## Features

- Fetches motivational quotes from ZenQuotes API.  
- Sends personalized emails to subscribers with retry logic and exponential backoff.  
- Supports multiple email frequencies (`daily` and `weekly`).  
- Logs all email attempts in a PostgreSQL database (`sent` or `failed`).  
- Sends a summary report of email delivery to the admin.  
- Handles errors gracefully, with detailed logging for troubleshooting.  

---

## Architecture

1. **Database Layer** (`db_helpers.py`):  
   - Manages PostgreSQL connections using a context manager.  
   - Tables:  
     - `users` – subscriber information and preferences.  
     - `email_logs` – logs of all email delivery attempts.  

2. **Quotes API Layer** (`quotes_api.py`):  
   - Fetches and validates quotes from ZenQuotes API.  
   - Selects random quotes for subscribers.  

3. **Email Layer** (`email_helpers.py`):  
   - Builds personalized email messages.  
   - Sends emails via SMTP with retry and exponential backoff.  
   - Updates logs and `last_email_received_at` timestamp.  
   - Sends daily summary to the admin.  

4. **Main Application** (`main.py`):  
   - Sets up users (one-time).  
   - Executes daily and weekly quote dispatch.  
   - Sends administrative summary.  

---

## Tech Stack

- Python 3.11+  
- PostgreSQL 12+  
- `smtplib` for SMTP email sending  
- `requests` for API calls  
- `python-dotenv` for environment variable management  
- Logging via Python's `logging` module  

---

## Setup Instructions

### 1. Clone the Repository

```bash
git clone https://github.com/faruksedik/mind_fuel_app.git
cd mind-fuel-app
```

### 2. Create Python Virtual Environment

```bash
python -m venv venv
source venv/bin/activate      # Linux/Mac
venv\Scripts\activate         # Windows
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a `.env` file in the project root:

```env
# PostgreSQL Database
PG_HOST=localhost
PG_PORT=5432
PG_DB=mindfuel_db
PG_USER=postgres
PG_PASSWORD=your_password

# SMTP Email Settings
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=your_email@example.com
SMTP_PASSWORD=your_email_password
FROM_EMAIL=your_email@example.com
ADMIN_EMAIL=admin@example.com
```

> ⚠️ **Note:** Do not use quotes (`"`) around values in the `.env` file.  

### 5. Initialize Database

Run the `setup_users()` function in `main.py` **once** to create tables and load initial users.

```bash
python main.py
```

### 6. Run the Application

Run the quote dispatch workflow:

```bash
python main.py
```

This will:  
1. Fetch quotes from ZenQuotes API.  
2. Send emails to daily and weekly subscribers.  
3. Update logs and last sent timestamps.  
4. Send a summary email to the admin.  

---

## Directory Structure

```
mindfuel/
│
├─ db_helpers.py        # Database management & context manager
├─ quotes_api.py        # Fetch and process quotes from API
├─ email_helpers.py     # Build and send emails with retry
├─ main.py              # Entry point for workflow
├─ config.py            # Optional static configuration (e.g., test users)
├─ logger_config.py     # Logging setup
├─ requirements.txt     # Python dependencies
├─ .env                 # Environment variables (DB, SMTP)
└─ logs/                # Rotating log files
```

---

## Logging

- Logs are stored in `logs/app.log` using a **rotating file handler**.  
- Logs include timestamp, level, module, function, and message.  
- Levels:  
  - `DEBUG` – Detailed operation info.  
  - `INFO` – Workflow progress and success messages.  
  - `WARNING` – Retry attempts or minor issues.  
  - `ERROR` – Failures and exceptions.  

---

## License

This project is licensed under the MIT License. See `LICENSE` file for details.
