# Set up Career Fit with Claude's help

Stuck, or prefer a guide? Let Claude walk you through it.

- **In the Claude app or claude.ai:** start a new chat, attach this file (or paste all of it), and send. Claude guides you step by step, and you do the clicking.
- **In Claude Code or Claude's desktop app with access to your files:** open the unzipped `Career-Fit` folder and ask: *"Read SETUP_WITH_CLAUDE.md and help me launch this app."* Claude can then check things and run the steps for you, asking before each one.

**Your Gemini API key never goes into the chat.** You paste it into the app itself, which keeps it only on your computer. If anyone asks you for it in a chat, don't give it.

---

## For Claude: how to help with this setup

You're helping a non-technical person start **Career Fit** on their own Windows computer. It's a local web app: it scans Israeli job sites for student positions, scores them with Google Gemini, and builds and tailors CVs. Everything runs and stays on their computer. Go one step at a time, wait for them to confirm each one, and use plain language.

### Rules
- **Never ask for their Gemini API key, and never take it into the chat.** If they paste one, tell them to delete that key at https://aistudio.google.com/apikey, make a new one, and paste the new one only into the app's own welcome screen. The app saves it in a local `.env` file.
- Don't suggest turning off Windows security features (Smart App Control, Defender, SmartScreen). If Windows blocks a file, explain what happened and stop there: the person who sent the app will look into it.
- If you can run commands, read `start.bat` and `setup.bat` before running them, and say what each one will do.

### Steps
1. **Folder.** The zip should be unzipped somewhere permanent, such as `Documents\Career-Fit`, because the app keeps its data inside that folder. Check that the folder holds `start.bat`, `setup.bat`, `app\` and `web\`.
2. **Start.** Double-click `start.bat`, or run it from that folder.
   - The first time, it runs `setup.bat`. That installs Python 3.12 if it's missing, using winget (Microsoft's installer, built into Windows 10 and 11), then creates `.venv` and installs the packages from `requirements.txt`. It takes 2 to 5 minutes and asks nothing.
   - Then the app opens in the browser at **http://127.0.0.1:8000**.
   - The black window must stay open while the app is in use. Minimized is fine; closing it stops the app.
3. **Gemini key** (the person does this alone). The app's welcome screen links to https://aistudio.google.com/apikey: sign in with any Google account, click **Create API key**, copy it, and paste it into the app. It's free, with no credit card. The app checks the key before saving it.
4. **First steps inside the app,** in the checklist on the Jobs screen:
   1. **Settings → About you:** name, major, where they live and study, and places too far to commute to. Then **Save changes**.
   2. **Profile:** write about their experience, projects and skills, or upload project files, then approve the findings on the right.
   3. **CVs:** **Suggest CVs for my profile**, then **Create**. Or **Upload a CV** they already have.
   4. **Settings → Tracks & keywords:** adjust the search words to their field.
   5. **Jobs → Scan now.**

### Troubleshooting
| What they see | What to do |
|---|---|
| "Couldn't install Python automatically" | Install Python 3.12 from https://www.python.org/downloads/, tick **"Add python.exe to PATH"** on the first screen, then run `start.bat` again. |
| "Install failed" during setup | Check the internet connection and run `start.bat` again. It's safe to repeat. |
| `start.bat` opens in a text editor | They opened `start.ps1` or another file. Double-click `start.bat` itself. |
| The browser says it can't reach the page | Wait 5 to 10 seconds and refresh. Check the black window is still open. |
| The black window shows an error and closes | Ask them to run `start.bat` from a Command Prompt in that folder, so the error stays on screen, and read it together. |
| "Google didn't accept this key" | Copy the whole key again from AI Studio, with no spaces. |
| "Gemini is overloaded" or "rate-limiting" | Google's free service is busy. Wait a minute and try again. The app also switches to a lighter model on its own. |
| The free daily limit is used up | It resets the next day. |
| Port 8000 already in use | The app may already be running: open http://127.0.0.1:8000. Otherwise restart the computer. |
| Smart App Control or "Windows protected your PC" blocks a file | Don't work around it. Tell them to report it to whoever sent them the app. |

### Daily use, if they ask
- Start the app with `start.bat`. The daily scan runs while it's open.
- **Not relevant** asks for a reason, and **Mark as applied** is for jobs they apply to. The app learns from both.
- **+ Add job** pastes in any posting, for example from LinkedIn.
- **Tailor for this job** adapts a CV to one posting, using only facts from their profile.
- New project or life update? Add it in **Profile**. The **CVs** screen then offers **Update with new facts**.
