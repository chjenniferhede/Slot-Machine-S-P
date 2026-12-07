# Zero Trust E-Voting System: Installation

Team Zero Trust: Andrew Gilbert, Edward Xie, Lekhya Rayidu, Aryan Pingle

These steps take a fresh computer to a running system in about five minutes. Once it is running, see the [User Manual](USER_MANUAL.md) for how to use it.

## What you need

- **Python 3.11 or later.** The system is tested with Python 3.11, 3.12 and 3.13.
- **Nothing else.** The system uses only Python's standard library, so there are no packages to install and no internet connection is needed.
- A terminal: **Terminal** on macOS, **PowerShell** on Windows, or any shell on Linux.

## Step 1: Check that Python is installed

Open a terminal and run:

```
python --version
```

You should see `Python 3.11` or higher. If `python` is not found, try `python3 --version` on macOS and Linux, or `py --version` on Windows, and use that word instead of `python` in every command below.

If Python is missing or older than 3.11, install the latest version from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** on the first screen of the installer, then close and reopen PowerShell.

## Step 2: Unzip the project and open a terminal in it

1. Unzip the submission. You get a folder named `E-Voting-System` containing `README.md`, `demo`, `docs`, `evote` and `tests`.
2. Open a terminal in that folder:
   - **Windows:** open the folder in File Explorer, click the address bar, type `powershell` and press Enter.
   - **macOS:** right-click the folder in Finder and choose **New Terminal at Folder**.
   - **Linux:** right-click inside the folder and choose **Open in Terminal**, or `cd` into it.

Every command below must be run from this folder.

## Step 3 (optional): Run the tests

```
python -m unittest
```

This runs 95 automated tests and takes about two minutes, because password hashing is deliberately slow. It should finish with:

```
OK
```

## Step 4: Create the first Admin and District Official accounts

Admins and Officials are created on this computer with the `seed` command. Run both commands below. Each one asks you to choose a password (at least 10 characters) and type it twice. Nothing appears on screen while you type; that is normal.

```
python -m evote seed --role admin --username admin
python -m evote seed --role official --username official
```

Each one ends with `Account created.`

The `seed` command must be typed into a real terminal. It refuses to run from an editor's "Run" button or when input is piped in, so that passwords are always typed by a person.

## Step 5: Start the system

```
python -m evote run
```

You will see:

```
=== E-Voting System ===
  1) Log in
  2) Exit
Choose an option:
```

To use the browser interface instead of the terminal menu, run this instead; it prints its address and opens your browser (see [User Manual section 13](USER_MANUAL.md#13-the-browser-interface)):

```
python -m evote web
```

For a demonstration, you can skip step 4 and double-click `Start-Demo.cmd` (or run `python -m demo`) instead: it creates demo accounts, prints them and starts the browser interface (see [User Manual section 13](USER_MANUAL.md#demo-accounts-and-the-one-step-demo-start)).

Log in with the Admin account you just created. From here, follow the [User Manual](USER_MANUAL.md). In short:

1. **Admin:** create an election, register one or more voters, then log out.
2. **Official:** open the election, then log out.
3. **Voter:** log in with the username and password the Admin set, and vote.
4. **Official:** close the election, then tally it.

## Where data is stored

The first run creates a folder named `evote-data` inside the project folder. It holds these files, each created the first time it is needed:

- `evote.db`: accounts, elections, ballots and the audit log
- `evote.db.ballot-key`: protects stored ballots from tampering
- `audit.key` and `audit.key.checkpoint`: protect the audit log from tampering

On macOS and Linux, the app checks that the database folder and files are accessible only to your user account. On Windows, choose a private folder. The app relies on its inherited access permissions.

### Using a separate database (for example, for a demo)

Put `--db` and a path **before** the command, and use the same path every time:

```
python -m evote --db demo-data/evote.db seed --role admin --username admin
python -m evote --db demo-data/evote.db seed --role official --username official
python -m evote --db demo-data/evote.db run
```

### Starting over

To start fresh, choose a new dedicated folder and repeat the three commands above with the new database path. This keeps your existing elections and accounts available at their original path.

## Troubleshooting

**`python` is not recognized / command not found**
Use `python3` (macOS, Linux) or `py` (Windows) instead. If none of them work, install Python as in Step 1.

**`No module named evote`**
The terminal is not in the project folder. Go back to Step 2 and open the terminal in the folder that contains `README.md`.

**An error mentioning `|`, `TypeError` or `SyntaxError` right at startup**
Your Python is older than 3.11. Install a newer version (Step 1).

**`The seed command must be run from an interactive terminal.`**
Run the `seed` command by typing it into Terminal or PowerShell, not from an editor's Run button.

**`The system is unavailable right now. Nothing further was changed.`**
The system found a problem with its data files and stopped to protect the election record. Common causes:

- On macOS or Linux, the data folder or its files can be read by other users. Fix with:
  ```
  chmod 700 evote-data
  chmod 600 evote-data/*
  ```
- A file inside the data folder was deleted, edited or replaced by hand, or an old copy of the database was restored without its matching key files.

If the data is only test data, the simplest fix is to start over (see above).

**`Login failed. Check your username and password.`**
Usernames are case-sensitive. After 5 failed attempts the account is locked for 15 minutes.

## Uninstalling

Delete the project folder. Nothing is installed anywhere else on the computer.
