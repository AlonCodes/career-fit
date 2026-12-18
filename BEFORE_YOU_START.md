# Before you start Career Fit

Prepare these once, about 10 minutes in total. After that you only double-click `start.bat`.

## Checklist

| What | Why | Time |
|---|---|---|
| A Windows 10 or 11 computer | The app runs on your own computer | – |
| Python 3.11 or newer | The app is written in Python | 5 min |
| A Google account | To get a free Gemini key, the AI the app uses | – |
| A Gemini API key | Lets the app read jobs and write CVs | 2 min |
| Internet connection | Job sites and Gemini are online | – |
| Optional: your current CV (PDF or Word) | The app can also build one from scratch | – |

## 1. Install Python

1. Go to **https://www.python.org/downloads/** and click the yellow **Download Python** button.
2. Run the file you downloaded.
3. **Important:** on the first screen, tick **"Add python.exe to PATH"** at the bottom, then click **Install Now**.
4. When it says "Setup was successful", close it.

**To check it worked:** press the Windows key, type `cmd`, press Enter, and type `python --version`. You should see `Python 3.12` or newer. If you see "not recognized", or the Microsoft Store opens instead, run the installer again: choose **Modify**, then **Next**, then tick **"Add Python to environment variables"**.

## 2. Get a free Gemini API key

You can do this before starting the app, or when the app asks for it on its first screen.

1. Go to **https://aistudio.google.com/apikey** and sign in with any Google account.
2. If asked, accept the terms.
3. Click **Create API key**, and choose any project, or let it create one.
4. Copy the key. It's a long line that starts with `AIza`.

**Good to know:**
- It's free and needs no credit card. The free tier allows about 20 requests a day on the main model. After that, the app switches to a lighter model on its own.
- Treat the key like a password: don't post it or send it to anyone. The app saves it only on your computer, in a file called `.env`.
- Lost it? Create a new one on the same page.

## 3. Download and unblock the app

1. Download the project as a ZIP: on the GitHub page, click **Code → Download ZIP**, or use the zip you were sent.
2. **Before you unzip it**, right-click the zip → **Properties** → tick **Unblock** at the bottom → **OK**.
   Windows blocks scripts that come from the internet. Without this step, Smart App Control or "Windows protected your PC" stops `start.bat`.
3. Unzip it somewhere permanent, such as `Documents\Career-Fit`. Your data is saved inside this folder, so don't delete it later.

## 4. Start it

Double-click **`start.bat`**.
- The first time, it installs what the app needs. It takes about a minute and asks nothing.
- Then the app opens in your browser at `http://127.0.0.1:8000`.
- **Keep the black window open** while you use the app. Minimized is fine. Closing it stops the app.

The app then walks you through the rest: pasting your Gemini key, About you, your profile, your CVs, and the first job scan. `HOW_TO_START.txt` has the same steps.

## If something goes wrong

| Problem | Fix |
|---|---|
| "Smart App Control blocked a file" or "Windows protected your PC" | You skipped the Unblock step. Delete the folder, unblock the zip (step 3), unzip again. For "Windows protected your PC", **More info → Run anyway** also works. |
| `start.bat` opens in an editor instead of running | Double-click `start.bat`, not `start.ps1`. |
| "Python is not installed" | Install it with **"Add python.exe to PATH"** ticked (step 1), then run `start.bat` again. |
| "Install failed" | Check your internet connection and run `start.bat` again. |
| The browser shows "can't reach this page" | Wait a few seconds and refresh. The app takes a moment to start. |
| "Google didn't accept this key" | Copy the whole key again from AI Studio, with no spaces. |
| "Gemini is overloaded" or "rate-limiting" | Google's free service is busy. Wait a minute and try again. |
| The daily limit is used up | It resets the next day. |
