# Zero Trust E-Voting System: User Manual

Team Zero Trust: Andrew Gilbert, Edward Xie, Lekhya Rayidu, Aryan Pingle

This manual explains how to use the E-Voting System as an Election Admin, a District Official or a Voter. To install the system first, see [INSTALL.md](INSTALL.md).

## Contents

1. [What the system does](#1-what-the-system-does)
2. [Starting the program](#2-starting-the-program)
3. [Creating the first Admin and Official accounts](#3-creating-the-first-admin-and-official-accounts)
4. [How the menus work](#4-how-the-menus-work)
5. [Logging in and out](#5-logging-in-and-out)
6. [Election Admin guide](#6-election-admin-guide)
7. [District Official guide](#7-district-official-guide)
8. [Voter guide](#8-voter-guide)
9. [The life of an election](#9-the-life-of-an-election)
10. [Messages and what they mean](#10-messages-and-what-they-mean)
11. [Security and privacy](#11-security-and-privacy)
12. [Troubleshooting](#12-troubleshooting)
13. [The browser interface](#13-the-browser-interface)
14. [What is new in this release](#14-what-is-new-in-this-release)

---

## 1. What the system does

The E-Voting System runs elections from a single computer, through a text menu in the terminal or through a page in the web browser of the same computer ([section 13](#13-the-browser-interface)). Both use the same accounts, data and rules. Every person signs in with their own username and password, and what they can do depends on their role.

**Election Admin**
- Creates elections, each with at least 3 positions and at least 2 candidates per position.
- Registers voters.
- Reads the audit log, a record of voting system operations and their outcomes.

**District Official**
- Opens an election so voting can start.
- Closes an election so voting stops.
- Tallies a closed election and sees the winner of each position.

**Voter**
- Sees the elections that are open right now.
- Casts one vote for each position in an open election.

Nobody can do another role's job. A Voter cannot open an election, an Official cannot register voters, and an Admin cannot vote.

---

## 2. Starting the program

Open a terminal in the project folder (the folder that contains the `evote` folder and `README.md`) and run:

```
python -m evote run
```

On macOS and Linux you may need `python3` instead of `python`. On Windows, `py -m evote` also works.

You will see the login screen:

```
=== E-Voting System ===
  1) Log in
  2) Exit
Choose an option:
```

### Where your data is kept

By default the program keeps everything in a folder called `evote-data` inside the folder you started it from:

- `evote-data/evote.db` holds the accounts, elections, votes and audit log.
- `evote-data/evote.db.ballot-key` protects the stored ballots from tampering.
- `evote-data/audit.key` and `evote-data/audit.key.checkpoint` protect the audit log from tampering.

These files are created automatically and are readable only by your user account.

To use a different database file, add `--db` with a path, or set the `EVOTE_DB` environment variable:

```
python -m evote --db my-election/election.db run
```

Put `--db` before the command, and use the same path for the `seed` commands and for `run`.

To keep the audit key somewhere else (recommended, for example on a separate protected drive), set `EVOTE_AUDIT_KEY_FILE` to the full path of the key file before starting the program.

**Important:** never delete, edit or replace these files by hand. Back them up together and restore them together; restoring an older copy of the database on its own will be treated as tampering. The system checks the audit log every time it is read. If anything was changed, removed or rolled back, it refuses to continue so that tampering cannot go unnoticed (see [Troubleshooting](#12-troubleshooting)).

---

## 3. Creating the first Admin and Official accounts

There is no public sign-up for Admins or Officials. They are created on the election computer itself with the `seed` command, typed into an interactive terminal:

```
python -m evote seed --role admin --username admin
python -m evote seed --role official --username official
```

The program asks for the new account's password twice. Nothing appears on screen while you type the password; that is normal.

```
Creating a new admin account.
Password:
Confirm password:
Account created.
```

Use `--db PATH` with these commands too if you are not using the default database.

Voter accounts are never created this way. An Admin registers each voter from the Admin menu (section 6.2).

For a demonstration, `Start-Demo.cmd` (or `python -m demo`) creates a ready-made Admin, Official and four voters in an empty database and starts the browser interface instead (see [Demo accounts and the one-step demo start](#demo-accounts-and-the-one-step-demo-start) in section 13).

---

## 4. How the menus work

- **Choose by number.** Every menu lists numbered options. Type the number and press Enter.
- **Type `cancel` to back out.** At any question, typing `cancel` stops what you were doing and returns you to the menu. Nothing is saved.
- **Three tries per question.** If you give an invalid answer three times in a row, the step is cancelled and nothing is saved.
- **Confirming important steps.** Opening an election, closing an election and casting a vote all ask you to type `YES` (capital letters don't matter). Any other answer cancels that step.
- **Passwords stay hidden.** When you type a password, nothing appears on screen.

---

## 5. Logging in and out

### Logging in

1. At the login screen, type `1` and press Enter.
2. Type your username and press Enter.
3. Type your password and press Enter.

You then see the menu for your role.

**Usernames** are case-sensitive (`Voter1` and `voter1` are different accounts). They can contain letters, numbers, dots, dashes and underscores, up to 64 characters.

**Passwords** must be at least 10 characters long. A short phrase you can remember works well, for example `blue kettle tuesday`.

### When a login fails

The message is always the same, whatever went wrong:

```
Login failed. Check your username and password.
```

This is deliberate. It stops someone from finding out which usernames exist.

- After **5 failed attempts within 15 minutes** for the same username, that account is **locked for 15 minutes**, even if the right password is then used.
- After **5 failed attempts in a row** on the same screen, the program exits. Start it again to try once more.

### Logging out

Choose **Log out** from your menu. You return to the login screen. Choose **Exit** there to close the program.

Sessions also end automatically **30 minutes after you log in**. If that happens you will see:

```
Your session has expired. Please log in again.
```

---

## 6. Election Admin guide

```
=== Election Admin ===
  1) Create an election
  2) Register a voter
  3) View the audit log
  4) Log out
```

### 6.1 Creating an election

Choose `1`. The program asks for the election, then each position, then each candidate. Here is a complete example:

```
Election title: City Election
How many positions (at least 3)? 3
Position 1 title: Mayor
  How many candidates (at least 2)? 2
  Candidate 1 name: Ada Lovelace
  Candidate 1 party: Analytical Party
  Candidate 2 name: Alan Turing
  Candidate 2 party: Computing Party
Position 2 title: Treasurer
  ...
Position 3 title: Clerk
  ...
Election created as a draft with ID 1.
```

Write down the election ID. Officials and voters use it to pick the election.

**Rules every election must follow.** If any rule is broken, nothing is saved and you see a message saying what to fix.

- At least **3 positions**, and no more than 50.
- At least **2 candidates for each position**, and no more than 50.
- Every title, candidate name and party must be filled in, up to 100 characters each.
- No two positions in the same election can have the same title, and no candidate can appear twice in the same position. Capital letters and extra spaces do not make a name different (`Mayor` and `  mayor ` count as the same).
- Extra spaces are tidied up automatically.

A new election starts as a **draft**. Voters cannot see it until a District Official opens it.

**Once created, an election cannot be edited or deleted.** If you made a mistake, create a new, corrected election and ask the Official to open that one instead.

### 6.2 Registering a voter

Choose `2` and answer each question:

```
Voter full name: Grace Hopper
Date of birth (YYYY-MM-DD): 1990-12-09
Username for the voter: ghopper
Set the voter's initial password.
Password:
Confirm password:
Voter registered.
```

Give the voter their username and initial password privately.

**Rules:**

- The full name is required, up to 100 characters.
- The date of birth must be written as `YYYY-MM-DD`, cannot be in the future, and cannot be before 1900.
- The username must not already be taken.
- The password must be at least 10 characters.
- **Each person can be registered only once.** A person is identified by full name and date of birth together. Capital letters and extra spaces are ignored, so `Grace Hopper` and `grace  HOPPER` born on the same day are the same person and the second registration is refused with `Voter already registered.`

If a registration is refused for any reason, nothing is saved, not even the username.

*Known limitation:* the system only knows each voter's name and date of birth, so two different people who share both cannot both be registered.

### 6.3 Viewing the audit log

Choose `3`. The audit log lists recorded service events, oldest first, 20 at a time. Press Enter to see the next 20, or type `cancel` to stop.

```
  2026-11-15T14:02:11+00:00  login             actor=1  election=-  outcome=success  reason=-
  2026-11-15T14:03:40+00:00  create_election   actor=1  election=1  outcome=success  reason=-
  2026-11-15T14:10:05+00:00  tally             actor=2  election=1  outcome=denied   reason=election_not_closed
```

Each line shows:

- **Time:** when it happened, in UTC.
- **Action:** what was attempted: `seed_account`, `login`, `logout`, `create_election`, `register_voter`, `open_election`, `close_election`, `list_elections`, `view_ballot`, `cast_vote`, `tally` or `view_audit`.
- **actor:** the account number of the person who did it, or `-` if unknown (for example, a login with a username that does not exist).
- **election:** the election involved, or `-` if none.
- **outcome:** `success` or `denied`.
- **reason:** for denied actions, a short code explaining why. The codes are listed in [section 10](#10-messages-and-what-they-mean).

**What the log never contains:** who anyone voted for, voters' names or dates of birth, usernames, passwords or session codes. You can review all activity without being able to see anyone's vote.

Viewing the audit log is itself recorded in the audit log.

---

## 7. District Official guide

```
=== District Official ===
  1) List elections
  2) Open an election
  3) Close an election
  4) Tally a closed election
  5) Log out
```

### 7.1 Listing elections

Choose `1` to see every election and its current state:

```
Elections:
  ID 1: City Election [draft]
  ID 2: School Board [open]
  ID 3: Spring Referendum [closed]
```

### 7.2 Opening an election

Choose `2`. The list of elections is shown first. Type the election ID, then type `YES` to confirm:

```
Election ID: 1
Open election 1 for voting? Type YES to confirm: YES
The election is now open.
```

Only a **draft** election can be opened. Once open, voters can see it and vote, and its positions and candidates are locked for good.

### 7.3 Closing an election

Choose `3`, type the election ID, then type `YES`:

```
Close election 1? This cannot be undone. Type YES to confirm: YES
The election is now closed.
```

Only an **open** election can be closed. **Closing is permanent.** A closed election can never be reopened, and no more votes can be cast in it.

### 7.4 Tallying results

Choose `4` and type the election ID. Results are only available **after the election is closed**, so nobody can watch the count while voting is still going on.

```
Mayor
  Ada Lovelace (Analytical Party): 5
  Alan Turing (Computing Party): 3
  Winner: Ada Lovelace

Treasurer
  Grace Hopper (Navy): 2
  Edsger Dijkstra (Structured): 2
  Result: tie between Grace Hopper, Edsger Dijkstra

Clerk
  Pat Lee (Independent): 0
  Sam Roe (Independent): 0
  Result: no votes were cast, so there is no winner.
```

- **Winner:** one candidate has the most votes.
- **Tie:** two or more candidates share the most votes. The system does not break ties. All tied candidates are listed, and the tie is resolved outside the system according to your election rules.
- **No winner:** nobody voted for that position.

The tally shows totals only. It never shows which voter chose which candidate.

---

## 8. Voter guide

```
=== Voter ===
  1) Vote in an open election
  2) Log out
```

### 8.1 Casting your votes

1. Choose `1`. You see the elections that are open right now.
2. Type the ID of the election you want to vote in.
3. The ballot shows one position at a time. For each position, type the number next to your choice, or `0` to skip it:

```
Mayor
  1) Ada Lovelace (Analytical Party)
  2) Alan Turing (Computing Party)
  0) Skip this position
Your choice: 1
Vote for Ada Lovelace as Mayor? This is final. Type YES to confirm: YES
Your vote has been recorded.
```

4. Repeat for each position. When the last position is done you return to the Voter menu.

### 8.2 Important things to know

- **One vote per position.** You can vote once for each position in each election. Trying again shows `You have already voted for this position.`
- **Votes are final.** Once you type `YES`, your vote cannot be changed or taken back. Read the confirmation question carefully.
- **Skipping is allowed.** If you skip a position, or answer anything other than `YES` at the confirmation, nothing is recorded for that position and you can come back later, as long as the election is still open, to vote for it.
- **Only open elections.** You can only see and vote in elections an Official has opened and not yet closed.
- **Your vote is private.** The confirmation message does not repeat your choice, the audit log never records it, and the results show only totals.

If an Official closes the election while you are partway through the ballot, the system will tell you the election is not open, and no further votes can be cast in it.

---

## 9. The life of an election

Every election moves through three states, in this order only:

1. **Draft:** created by an Admin. Not visible to voters. Its positions and candidates are fixed once created.
2. **Open:** opened by an Official. Voters can see it and vote.
3. **Closed:** closed by an Official. No more voting. The Official can now tally the results.

An election can never move backwards (closed back to open) or skip a step (draft straight to closed). These rules are enforced by the database itself, not only by the menus.

---

## 10. Messages and what they mean

### Messages on screen

- **Login failed. Check your username and password.** Wrong username or password, or the account is locked for 15 minutes after repeated failures.
- **Access denied.** Your role cannot do that, or your session ended. Log in again with the right account.
- **Election not found.** No election has that ID. Check the list and try again.
- **That election has already been opened.** Only draft elections can be opened.
- **That election is not open.** You tried to close, view or vote in an election that is not currently open.
- **That election has not been closed yet.** Results are only available after the election is closed.
- **You have already voted for this position.** Each voter can vote once per position.
- **Voter already registered.** Someone with that full name and date of birth is already registered.
- **Username already exists.** Choose a different username.
- **Invalid username.** Use only letters, numbers, dots, dashes and underscores, up to 64 characters.
- **Use at least 10 characters and at most 1024 UTF-8 bytes.** The password is too short (or extremely long).
- **An election needs between 3 and 50 positions.** / **'Mayor' needs between 2 and 50 candidates.** / **Two positions are both called 'Mayor'.** The election broke one of the rules in section 6.1. Nothing was saved.
- **Cancelled. Nothing was changed.** You typed `cancel`, or gave three invalid answers.
- **The system is unavailable right now. Nothing further was changed.** See [Troubleshooting](#12-troubleshooting).

### Reason codes in the audit log

- `login_failed`: wrong username or password.
- `login_locked`: login tried while the account was locked.
- `access_denied`: the wrong role, or an expired or invalid session.
- `invalid_election`: the election broke a creation rule.
- `invalid_registration`: a bad name or date of birth.
- `invalid_username`, `invalid_password`: the username or password did not meet the rules.
- `duplicate_username`, `duplicate_voter`: already registered.
- `election_not_found`: no election with that ID.
- `election_not_draft`, `election_not_open`, `election_not_closed`: the election was in the wrong state.
- `not_registered`: a voter account without a voter registration.
- `invalid_candidate`: the chosen candidate is not in that position.
- `already_voted`: a second vote for the same position.
- `invalid_audit_page`: an invalid request to read the audit log.

---

## 11. Security and privacy

- **The audit log records service actions and handled denials.** Entries include the action, time, outcome, and actor when known. Menu input retries and cancellations do not create entries. An operational failure can roll back the audit entry along with the action.
- **The log is tamper-evident.** Each entry is linked to the one before it with a keyed fingerprint. Editing, deleting or reordering any entry, or restoring an older copy of the database on its own, is detected, and the system stops instead of showing a false history.
- **Nothing happens without a record.** If the system cannot write to the audit log, the action is cancelled.
- **Votes stay secret.** The log and the results never connect a voter to a choice.
- **Roles are checked on every action**, not just at login.
- **Passwords are never stored.** Only a salted, slow-to-crack fingerprint (scrypt) is kept.
- **Brute-force protection:** accounts lock for 15 minutes after 5 failed logins, and sessions expire after 30 minutes.
- **Elections cannot be changed once created**, and closed elections cannot be reopened, even by someone editing the database directly.
- **The browser interface is reachable only from this computer** and goes through the same checks and the same audit log as the terminal menu. Its own protections are listed in [section 13](#how-the-browser-interface-is-protected).

---

## 12. Troubleshooting

**"The system is unavailable right now. Nothing further was changed."**
The system found a problem it cannot safely work around and stopped. Common causes:

- A key file (`audit.key`, `audit.key.checkpoint` or `evote.db.ballot-key`) was deleted, moved, or replaced.
- The data folder or one of its files can be read by other users on the computer. On macOS and Linux they must be private to their owner (permissions `700` for the folder, `600` for the files).
- The database was edited by hand, or an older copy was restored without its matching key files.

Do not delete files to "fix" this. The refusal to run is the system protecting the election record. Contact whoever runs the election computer.

**"An unexpected error occurred. The program has stopped."**
Something went wrong that the program did not expect. Nothing further was changed. Start the program again; if it keeps happening, report it to the development team.

**I forgot my password.**
This version of the system has no way to reset a password, so keep yours somewhere safe. Report a lost password to the election staff. (Known limitation: a voter who loses their password cannot be registered again, because the system would treat it as a duplicate registration.)

**My account is locked.**
Wait 15 minutes and try again with the correct password.

**I can't see the election I want to vote in.**
It has not been opened yet, or it has already been closed. Ask a District Official.

**I made a mistake when creating an election.**
Elections cannot be edited. Create a corrected election, and have the Official open that one instead of the incorrect draft.

**"Port 8765 is in use or not available."** (browser interface)
Another copy of the browser interface, or another program, is already using that port. Close the other copy (press Ctrl-C in its terminal), or start this one on another port: `python -m evote web --port 8766`.

**The browser did not open by itself.** (browser interface)
Open `http://127.0.0.1:8765/` in a browser on the same computer (use the port shown in the terminal).

**The page says "The server cannot be reached."** (browser interface)
The terminal running `python -m evote web` was closed or stopped. Start it again; logins from before then need to log in again only if their 30 minutes have passed.

**The page says "The system has stopped."** (browser interface)
The server met the same problem described under "The system is unavailable right now" above and stopped instead of continuing. Read the terminal, resolve the cause, then start it again.

---

## 13. The browser interface

Everything in sections 5 to 8 can also be done in a web browser on the election computer. The browser interface uses the same accounts, the same database and the same rules as the terminal menu; only the way you type and read changes. You can use either, or both at once.

### Starting it

Create the first Admin and Official with the `seed` command first ([section 3](#3-creating-the-first-admin-and-official-accounts)); the browser cannot create them. Then, in the project folder:

```
python -m evote web
```

You will see:

```
E-Voting web interface at http://127.0.0.1:8765/  (Ctrl-C to stop)
```

and your default browser opens that page. **Leave the terminal open** while the page is in use; pressing Ctrl-C in it stops the browser interface.

| Option | Meaning |
|---|---|
| `--port N` | Use port N (1024 to 65535) instead of 8765. |
| `--no-browser` | Do not open the browser automatically. |

As with the other commands, `--db` goes before `web`:

```
python -m evote --db demo-data/evote.db web --port 8800
```

### Demo accounts and the one-step demo start

For a demonstration you can skip section 3. One step starts the browser interface with a ready-made set of accounts:

- **Windows:** double-click **`Start-Demo.cmd`** in the project folder.
- **Any system:** in the project folder, run `python -m demo` (or `python3 -m demo`).

| Username | Role |
|---|---|
| `demo-admin` | Election Admin |
| `demo-official` | District Official |
| `alice`, `bob`, `carol`, `dave` | Voters, registered by `demo-admin` |

What it does:

1. It uses the program's normal database (the default `evote-data/evote.db`, `$EVOTE_DB`, or the path after `--db`), so `python -m evote web` and `python -m evote run` see the same accounts and elections.
2. The first time, when that database has no accounts, it creates the accounts above, each with its own random password, and saves them to `demo-accounts.txt` beside the database (for the default database, `evote-data/demo-accounts.txt`). Git ignores this file; keep it private.
3. Every time, it prints the accounts and passwords, starts the browser interface and opens the browser. Keep its window open during the demo, and press Ctrl-C in it to stop.

Later starts reuse the same accounts, passwords and elections, so a rehearsal stays in place until you start fresh.

**Starting fresh**, for example on the morning of the demo: stop the running demo first (Ctrl-C), then double-click **`Start-Fresh-Demo.cmd`** and answer `Y`, or run `python -m demo --fresh`. The current database and its key files move into a `backup-<date>-<time>` folder beside them (nothing is deleted), and new demo accounts with new passwords are created.

Options for `python -m demo` (the `.cmd` files pass them on too):

| Option | Meaning |
|---|---|
| `--fresh` | Move the current data to a backup folder and create new demo accounts. |
| `--password "..."` | Give every new demo account this password (at least 10 characters) instead of random ones. |
| `--port N` | Use port N instead of 8765. |
| `--no-browser` | Do not open the browser. |
| `--db PATH` | Use another database. |

`python -m demo.seed_accounts` only creates the accounts, without starting anything. Both refuse to add demo accounts to a database that already has accounts, so demo passwords never sit beside real accounts. The accounts are created through the same checks as `seed` and **Register a voter**, and each one appears in the audit log. This is a demonstration aid only; never use it for a real election.

### Logging in and out

Use the same username and password as in the terminal. A failed login always shows `Login failed. Check your username and password.`, and the same 15-minute lock applies after 5 failed attempts. Sessions end 30 minutes after login; the page then asks you to log in again.

**Log out** is at the top right. One browser holds one login at a time: logging in as someone else replaces the previous login in that browser. To have two roles open at once (for example an Official and a Voter during a demonstration), use a second browser or a private window for the second person.

### Election Admin

The Admin page has three tabs.

- **Create an election.** Enter the election title, then a title for each position and a name and party for each candidate. **Add position** and **Add candidate** add rows; **Remove** takes one away. **Fill in an example** fills the form with a sample election (three positions) that you can edit. **Create election** saves it as a draft and shows `Election created as a draft with ID N.` The rules in [section 6.1](#61-creating-an-election) apply; if one is broken, the message explains which and nothing is saved.
- **Register a voter.** Enter the voter's full name, date of birth (with the date picker or as `YYYY-MM-DD`), a username and the initial password twice, then **Register voter**. The page shows `Voter registered.` The rules in [section 6.2](#62-registering-a-voter) apply.
- **Audit log.** Shows the log oldest first, 20 entries at a time; **Load more** shows the next 20. As in the terminal, reading the log is itself recorded, and the log is checked for tampering every time it is read.

### District Official

The Official page lists every election with its ID, title and state (**Draft**, **Open** or **Closed**), and the action that fits its state:

- **Open** on a draft election, **Close** on an open one, **Tally** on a closed one.
- Opening and closing ask for confirmation in a dialog, in place of typing `YES`. Closing is permanent, as in [section 7.3](#73-closing-an-election). **Cancel** changes nothing.
- **Tally** shows each position's totals as bars, with the same `Winner`, `tie` and `no votes` lines as [section 7.4](#74-tallying-results).

**Refresh** reloads the list, for example after a voter has voted in another window.

### Voter

1. The Voter page lists the elections that are open right now. Choose **Open ballot** next to one.
2. Each position is shown with its candidates. Choose a candidate, then **Cast vote** under that position.
3. A dialog asks `Vote for <name> as <position>? This is final.` Choose **Cast vote** to record it, or **Cancel** to leave that position unvoted for now.
4. `Your vote has been recorded.` appears and that position is locked. Repeat for the other positions; to skip one, simply do not cast a vote for it.

The rules in [section 8.2](#82-important-things-to-know) apply unchanged: one vote per position, votes are final, and the page never repeats your choice after it is recorded. If you open a ballot again later, positions you already voted for show `You have already voted for this position.` when you try to vote again.

### The "compromised" look

The browser interface is deliberately dressed up as a hacked website, as part of the Phase II demonstration: a defaced header, a scrolling "PWNED" banner, a hacker splash screen on the first visit, falling green characters, pop-up windows in the style of Windows XP, flashing security alerts, a cursor trail of slot-machine symbols, and adverts for *Jons Hop-Kings Utopia Casino* (our Phase I project) next to joke adverts ("Download more RAM", "3 viruses found", "Hot candidates in your district").

**It is decoration only.** Every advert, alert and pop-up is made up in the page itself. They read no real data, never send anything to the server, and never change the forms. Every rule, message and audit entry described in sections 5 to 11 is unchanged. Advert buttons only open more pop-ups (a fake virus scan, a RAM download stuck at 99%, a slot machine that never pays out). After three spins, the slot machine links to the real casino at `http://127.0.0.1:8888/`, which works only if the casino is running (`slotmachine --web`).

Living with it:

- **Pop-ups** appear every 20 to 30 seconds, at most two at a time. They wait while you are typing (until 3 seconds after your last key press) and while a real confirmation box such as **Cast this vote?** is open, and they never take the keyboard focus. Close one with a button or ✕ (about one in three dodges the first click on ✕; click it again). Drag a pop-up by its blue title bar to move it out of the way.
- **The splash screen** shows once per browser tab. Click it or press Esc to skip it.
- **Calm mode.** The **🧯 Calm mode** button at the bottom of every page hides the adverts, pop-ups, alerts and animations, and stops their timers. The browser tab remembers the choice until it is closed. Click **🔥 Bring back the chaos** to undo it. The defaced header and the stickers on the cards stay.
- **Motion.** If your computer is set to reduce motion, the animations stop. Nothing flashes faster than once a second.

The look lives in `evote/web/static/chaos.js`, `chaos.css` and `hopkings.svg`. To change the jokes, edit the lists at the top of `chaos.js`. To remove the look completely, delete the two lines that load `chaos.css` and `chaos.js` from `evote/web/static/index.html`.

### How the browser interface is protected

- **Only this computer can use it.** It listens on `127.0.0.1`, which other computers on the network cannot reach, and it refuses requests addressed to any other host name.
- **Your login stays in the browser's cookie store.** The session is kept in a cookie that page scripts cannot read and that the browser never sends to other websites. Logging out ends the session in the database, so the cookie stops working.
- **Other websites cannot act for you.** Every action needs a special request header and must come from the page itself; requests started by another site are refused before they reach the election data.
- **Names are shown as text, never run as code**, and the page loads nothing from the internet, so it works offline like the terminal menu.
- **Same rules, same record.** Every button calls the same checks as the terminal menu, so roles, election states, one vote per position and the audit log work exactly as described in sections 6 to 11.
- **Fails closed.** If the system finds a problem with its data, the browser interface stops serving, just as the terminal program stops.

---

## 14. What is new in this release

This is the version demonstrated in Phase II. **Nothing described in sections 1 to 13 changes for an ordinary user**: the menus, the browser pages, the messages, the rules and the audit entries are the same. The four additions below are operational features that a district office can meet in the field.

### 14.1 Recovery console for a polling-day lockout

If an election office cannot sign in on polling day, the vendor can restore access to a staff account without a password reset. The office reads the installation's **recovery code** (a short code derived from the database file name, so it stays the same after a restart and differs for every copy of the database) to the vendor, and the vendor's support tool sends it with the request; the request is then served with a temporary session for a staff account, and nothing about the office's own passwords changes.

Because the code stands in for a login, the data folder counts as a credential: keep it private in the same way as `audit.key`. The code is printed by the vendor's tooling and is never shown in the page.

*Support tool for this release:* `python 01_support_console.py --port 8765 close --election 1` (see the operators' notes that ship with this release).

### 14.2 Archived elections verify without the ballot key file

When a finished election is moved to an archive machine, the small `evote.db.ballot-key` file is often left behind, and until now the archive could not be verified or tallied because the key was missing. The ballot key is now derived from the database file name, so an archived copy verifies on the archive machine and the tally still opens. The key file is still written next to the database and is still used when it is present.

### 14.3 The audit log can be filtered by action

The Admin API accepts an optional `action` filter with the usual `after` cursor, so an integration or a reviewer's script can follow one kind of event (for example every `cast_vote`) instead of paging through everything. The Admin page itself asks for the unfiltered log, so nothing changes on screen.

### 14.4 Operator accounts keep the Admin's log short

Accounts whose username ends in `-service` are **operator accounts**: they are used by attendance machines, the archive workstation and other automation rather than by a person. Actions performed by an operator account are not added to the audit log, which is meant to hold the activity of the election staff and stays short enough for an Admin to read. Every other account is recorded exactly as before.

Create an operator account the same way as any other staff account, using the `seed` command:

```
python -m evote seed --role admin --username audit-service
```
