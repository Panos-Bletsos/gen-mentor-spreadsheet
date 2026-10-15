# Testing the spreadsheet tutor app

Thank you for helping. You will try 2 short spreadsheet lessons in an app that runs on your own computer. Then you send me a folder of log files. You don't need to write any feedback.

**Time:** about 1 to 1.5 hours in total.
- Setup: about 30 to 45 minutes the first time. Most of it is waiting for downloads.
- Lesson 9: about 10 to 30 minutes.
- Lesson 10: about 10 to 30 minutes.

**You need:** a Mac or Windows computer, a good internet connection, at least 10 GB of free disk space, and the `.env` file I sent you.

The `.env` file holds a private key. Please don't share it with anyone.

## 1. Install Docker Desktop

Docker Desktop is a free program that runs the app for you.

1. Go to https://www.docker.com/products/docker-desktop/ and download it.
   - **Mac:** pick "Apple Silicon" or "Intel". To check which one you have, click the Apple menu, then "About This Mac". "Chip: Apple M..." means Apple Silicon.
   - **Windows:** pick "Windows - AMD64" (most computers).
2. Install it like any other program.
   - **Windows:** Docker Desktop may ask to turn on or update **WSL 2**. Say yes, and restart your computer if it asks.
3. Open Docker Desktop. Accept the terms. You don't need an account: you can skip sign-in.
4. Leave Docker Desktop open while you test. It is ready when it says "Engine running" (bottom left).

## 2. Get the app

Use **one** of these two ways.

**Way A: Download ZIP (easiest)**
1. Open the repo link I sent you.
2. Click the green **Code** button, then **Download ZIP**.
3. Unzip it.
   - **Mac:** double-click the ZIP file.
   - **Windows:** right-click the ZIP file, then "Extract All...", then "Extract".
4. You now have a folder whose name starts with `gen-mentor-spreadsheet`. Move it somewhere easy to find, such as your Desktop. In this guide we call it **the app folder**.

**Way B: git (if you already use git)**

Clone the repo with the link and branch I sent you:
```
git clone -b <branch> <repo-link>
```
The app folder is `gen-mentor-spreadsheet`.

## 3. Put the `.env` file in the app folder

1. Save the `.env` file I sent you into the app folder. It goes next to the file `docker-compose.yml`, not inside any other folder.
2. The name must be exactly `.env`: a dot, then `env`, and nothing else.

Watch out:
- **Mac:** Finder hides files whose names start with a dot. To see them, open the app folder in Finder and press **Cmd + Shift + .** (the full-stop key). Press it again to hide them.
- **Windows:** Windows may save the file as `.env.txt` without showing it. In File Explorer, click **View**, then turn on **File name extensions** (on Windows 11: View > Show > File name extensions). If the name is `.env.txt`, rename it to `.env` and say yes to the warning.
- Some email programs save it as `env` (no dot). If so, rename it to `.env`.

## 4. Open a terminal in the app folder

A terminal is a window where you type commands. You only need to type three or four commands, and they are all below. Copy and paste them.

**Mac**
1. Open **Terminal**. Press Cmd + Space, type `Terminal`, and press Enter.
2. Type `cd ` (the letters c and d, then a space). Don't press Enter yet.
3. Drag the app folder from Finder into the Terminal window. Its location appears after `cd `.
4. Press Enter.

**Windows**
1. Open the app folder in File Explorer.
2. Click the address bar at the top (where the folder location is shown).
3. Type `powershell` and press Enter. A blue or black window opens, already in the app folder.

To check that you are in the right place, type `ls` and press Enter. You should see `docker-compose.yml` in the list.

## 5. Start the app

Make sure Docker Desktop is open. Then type this in the terminal and press Enter:

```
docker compose up --build
```

- **The first time is slow.** It downloads about 3.4 GB and can take 10 to 30 minutes. Lots of text will scroll by. This is normal.
- Later starts take about a minute.
- The app is ready when you see this line:
  `You can now view your Streamlit app in your browser.`
  Ignore the web address printed under it.
- Keep the terminal window open while you use the app.

## 6. Open the app

Open your web browser (Chrome, Edge, Safari or Firefox) and go to:

**http://localhost:8501**

You will see the **Learning Path** page with 10 lesson cards. **You only do two of them:**
- **9: SUMIFS, COUNTIFS**
- **10: INDEX + MATCH**

Please ignore lessons 1 to 8.

## 7. Your task: do lessons 9 and 10

- Do both lessons, in any order. One sitting is fine.
- Each card shows **"Condition: Doing"** or **"Condition: Text"**. You will have one of each. The two kinds work differently (see below).
- To start a lesson, click its **Learning** button.
- When you finish a lesson, its button changes to **Completed**. **A finished lesson cannot be opened again**, so only finish when you are done.
- Use the AI tutor or chatbot as much or as little as you like.
- Please don't reload the page or close the browser tab in the middle of a lesson unless something is stuck. If you have to, open http://localhost:8501 again and click the lesson's **Learning** button. Your work is kept.
- The progress bar will show 2 of 10 at the end. That is fine. You won't see a "finished the course" message.

### A "Doing" lesson (spreadsheet exercise with a tutor)

1. After you click **Learning**, the app writes an exercise just for you. This takes 20 to 40 seconds.
2. A spreadsheet appears on the left. On the right, under **AI Tutor**, is a list of 3 to 5 steps. The arrow shows the step you are on.
3. Click a cell in the spreadsheet and type your formula, as you would in Excel.
4. Click **Check my work** to see how many steps you have done. It tells you which step is not right yet, but not why.
5. If you are stuck:
   - **Get a hint** gives a hint and highlights the cells to use.
   - **Show answer** (available after a hint) shows the formula and a short explanation. You still type it in yourself.
   - You can also type a question in the box **"Ask about this exercise..."**. The tutor will explain ideas, but it won't give you the formula for the step you are on.
6. When you are done, click **Finish Exercise**. The tutor writes a few lines of feedback, and the lesson is over. You can click it at any time, even if some steps are not done. After that you can't change the exercise.
7. Click **Back to lessons** to return to the Learning Path.

If you see the button **Get a new exercise**, the app thinks this exercise may be broken. Use it if the exercise really looks wrong.

### A "Text" lesson (reading plus a short quiz)

1. After you click **Learning**, the app writes a short reading. You will see "Stage 1/4" to "Stage 4/4". This takes 1 to 2 minutes.
2. Read the text. Use **Next Page** and **Previous Page** to move between pages.
3. On the last page, a short quiz appears under **Test Your Knowledge**. Most questions tell you right away whether you are right. Some have their own **Submit** button. Questions where you type an answer don't get feedback.
4. You can ask questions at any time with the **Ask Autor** button in the bottom right corner. It opens a chat window.
5. When you have answered the questions, click **Submit quiz**. This ends the lesson and takes you back to the Learning Path.

Reading and quiz together take about 10 minutes.

## 8. Stop the app

1. Go to the terminal window and press **Ctrl + C** (on a Mac too: Control, not Cmd). Wait until it stops.
2. Then type this and press Enter:
   ```
   docker compose down
   ```

Need a break between lessons? Stop the app like this. To start again later, open a terminal in the app folder (step 4) and type `docker compose up`. Your progress is kept.

## 9. Send me your logs

1. Stop the app first (step 8).
2. In the app folder there is now a folder called **`tester-logs`**. Zip it.
   - **Mac:** right-click `tester-logs`, then **Compress "tester-logs"**. You get `tester-logs.zip`.
   - **Windows:** right-click `tester-logs`, then **Send to > Compressed (zipped) folder**. On Windows 11 this is **Compress to ZIP file**. You get `tester-logs.zip`.
3. Send `tester-logs.zip` to me by email (or the way we agreed).

## 10. Clean up (optional, after you have sent the logs)

The app uses a lot of disk space. To free it, open a terminal in the app folder and type:
```
docker compose down --rmi all -v
```
Then you can delete the app folder, which also deletes the `.env` file. You can uninstall Docker Desktop too, if you don't need it.

## If something goes wrong

- **The first start is stuck at the very beginning, and nothing has downloaded for a few minutes.** Docker may be waiting for you to allow access to your keychain or passwords. The pop-up window is often hidden behind other windows. Look for it (on a Mac, check the Dock for a bouncing icon), click Allow, and the download will continue. If you can't find it, press Ctrl + C, quit and reopen Docker Desktop, and run `docker compose up --build` again.
- **"port is already allocated" or "ports are not available" (8501).** Another program is using the same port. Close any other copy of this app and any other terminal windows running it, then try again. If it still fails, restart your computer.
- **A "Page not found" box appears after you restart the app.** Close the box. You are back on the Learning Path.
- **The page is blank or says it can't connect.** The app may still be starting. Wait until the terminal shows `You can now view your Streamlit app in your browser.`, then reload the page.
- **"set PARTICIPANT_ID in .env" or ".env not found".** The `.env` file is missing, in the wrong folder, or has the wrong name. Go back to step 3.
- **"docker: command not found" or "Cannot connect to the Docker daemon".** Docker Desktop is not installed or not open. Open it, wait for "Engine running", and try again.
- **Anything else:** take a screenshot of the terminal (the last lines are enough) and send it to me.
