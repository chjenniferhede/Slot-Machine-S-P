# Zero Trust E-Voting

Team Zero Trust: Andrew Gilbert, Edward Xie, Lekhya Rayidu, Aryan Pingle

**Phase II (The Adversary) build**, maintained for the course project by Team NOT A TEAM: Debjeet Chakravorty, Matthew Winter, Xinglai Pang, Jennifer He. See [section 14 of the user manual](docs/USER_MANUAL.md#14-what-is-new-in-this-release) for what this release adds: the recovery console, archived-election verification, the audit-log action filter and operator accounts. The behaviour described in the rest of this README is unchanged.

Full documentation:

- [Installation instructions](docs/INSTALL.md): step-by-step setup, data files and troubleshooting
- [User manual](docs/USER_MANUAL.md): every menu for Election Admins, District Officials and Voters, all messages explained, and the security features

The quick-start below covers the essentials.

## Set up and start

Open a terminal in the repository folder. Use Python 3.11 or later. No packages need to be installed.

On your first run, create an election admin and a district official. Each command prompts you to choose and confirm a password of at least 10 characters. The terminal hides what you type.

```powershell
python -m evote seed --role admin --username admin
python -m evote seed --role official --username official
```

Start the app with `python -m evote run`. Choose **Log in** and enter the username and password you set. Usernames are case-sensitive. Use **Log out** to switch roles and **Exit** from the login screen to quit.

Or use the browser interface: `python -m evote web` starts it on `http://127.0.0.1:8765/` and opens your browser. It offers every menu below with the same accounts, data and rules; see [User Manual section 13](docs/USER_MANUAL.md#13-the-browser-interface). Leave the terminal open while using it and press Ctrl-C there to stop it. For the Phase II demo it is dressed up as a hacked site full of pop-ups and casino adverts; that is decoration only, and the **🧯 Calm mode** button at the bottom of the page hides it ([details](docs/USER_MANUAL.md#the-compromised-look)).

## Election admin

1. Choose **Create an election**. Enter a title and at least three positions. Add at least two candidates per position and enter each candidate's name and party. The election starts as a draft.
2. Choose **Register a voter**. Enter the voter's full name, birth date in `YYYY-MM-DD` format, username, and initial password. Use a unique username and wait for **Voter registered.** before signing in as that voter.
3. Choose **View the audit log** to review recorded actions and outcomes. Ballot choices are private.

## District official

1. Choose **List elections** to see election IDs and states.
2. Choose **Open an election**, enter the draft election's ID, and type `YES` to open voting.
3. When voting is over, choose **Close an election**, enter its ID, and type `YES`. Closing is final.
4. Choose **Tally a closed election** and enter its ID. Results show each candidate's total and the winner for each position. A tie lists all candidates sharing the lead. A position with zero votes has no winner.

## Voter

Sign in with the credentials the admin gave you. Choose **Vote in an open election** and enter the election ID. For each position, enter a candidate number or enter `0` to skip. Type `YES` to record your choice. Each confirmed vote is final, and you can vote only once per position.

## Local data

The app saves data in `evote-data/evote.db`. Use a private folder and keep the database and its key files together when backing it up. To start a separate demo, use `--db` before the command and use the same path for both seed commands and for startup.

```powershell
python -m evote --db demo-data/evote.db seed --role admin --username admin
python -m evote --db demo-data/evote.db seed --role official --username official
python -m evote --db demo-data/evote.db run
```

### One-step demo

Double-click **`Start-Demo.cmd`** (Windows), or run `python -m demo`. The first time, it creates `demo-admin`, `demo-official` and four voters (`alice`, `bob`, `carol`, `dave`) with random passwords, saved to `evote-data/demo-accounts.txt` (ignored by Git). Every time, it prints the accounts and starts the browser interface. Later starts keep the same accounts and elections. **`Start-Fresh-Demo.cmd`** (or `python -m demo --fresh`) moves the old data to a backup folder and starts clean. Details are in [User Manual section 13](docs/USER_MANUAL.md#demo-accounts-and-the-one-step-demo-start).
