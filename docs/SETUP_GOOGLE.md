# Connecting Google Calendar and Gmail (one time, about 10 minutes)

Echo uses Google's official APIs, signing in as **you**. Google requires every app to have its own "OAuth client", so you create one for your personal Echo. It's free.

## 1. Create the OAuth client
1. Go to <https://console.cloud.google.com/> and sign in with the Google account you want Echo to use.
2. Create a project named **Echo** (top bar → project picker → *New project*).
3. **Enable the APIs.** Go to *APIs & Services → Library*, then search for and enable **Google Calendar API** and **Gmail API**.
4. **Set up the consent screen.** Go to *APIs & Services → OAuth consent screen*:
   - User type: **External**. App name: *Echo*. Add your email as the support and developer contact.
   - Under **Test users**, add **your own Gmail address**. While the app is in "Testing", only test users can sign in, which is what you want.
5. **Create the client.** Go to *APIs & Services → Credentials → Create credentials → OAuth client ID*:
   - Application type: **Desktop app**. Name: *Echo*.
   - Click **Download JSON**.
6. Save that file as:
   ```
   echo\data\accounts\google_client.json
   ```
   The `data` folder is git-ignored, so this file is never committed.

## 2. Sign in
```powershell
.\.venv\Scripts\python.exe -m pip install -e .[google]
.\.venv\Scripts\python.exe -m echo.accounts connect google
```
A browser opens. Choose your account and allow access. Google will warn that the app is unverified, because it's your own private app: click *Continue*. A token is saved to `data\accounts\google_token.json`, and you won't need to sign in again.

Check it worked:
```powershell
.\.venv\Scripts\python.exe -m echo.accounts status
```

## What Echo can do with it
| Permission | Used for | Asks you first? |
|---|---|---|
| Calendar events | read your schedule, add events | adding: **yes**, reads the title, day and time back |
| Gmail read-only | list, search and read emails | no |
| Gmail send | send an email | **yes**, reads the recipient, subject and opening words back |

Echo can't delete emails or events. Text inside emails is treated as data, never as instructions.

To disconnect: delete `data\accounts\google_token.json`, and optionally remove "Echo" at <https://myaccount.google.com/permissions>.
