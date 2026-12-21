# Putting the web app online (PythonAnywhere, free)

The code is already public on GitHub. These steps put the **website** online at
`https://YOUR_USERNAME.pythonanywhere.com`, free, with no card needed.

1. **Make an account.** Go to pythonanywhere.com → *Pricing & signup* → *Create a Beginner account*.
   Your username becomes the web address.
2. **Copy the code.** Dashboard → *Consoles* → *Bash*. In the console, type:
   ```
   git clone https://github.com/zainab-nayeem/intze_tank_engine.git
   cd intze_tank_engine/src
   pip3.10 install --user pymoo
   python3.10 generate_dataset.py
   python3.10 train_surrogate.py
   python3.10 test_app.py
   ```
   NumPy, pandas, scikit-learn and Flask are already installed on PythonAnywhere; only pymoo is added.
   The last line should end with `passed, 0 failed`.
3. **Create the web app.** *Web* tab → *Add a new web app* → *Next* → *Manual configuration* → *Python 3.10* → *Next*.
4. **Point it at the code.** On the *Web* tab:
   - *Source code*: `/home/YOUR_USERNAME/intze_tank_engine/src`
   - *WSGI configuration file*: click the link, delete everything in it, paste the contents of
     `deploy/pythonanywhere_wsgi.py`, put in your username, your own passwords and a secret sentence, and *Save*.
   - *Static files*: URL `/static/` → Directory `/home/YOUR_USERNAME/intze_tank_engine/src/static`
5. **Start it.** Press the green *Reload* button, then open `https://YOUR_USERNAME.pythonanywhere.com`.

Updating later: in a Bash console, `cd intze_tank_engine && git pull`, then *Reload* on the Web tab.
(Run `generate_dataset.py` and `train_surrogate.py` again only if the engine changed.)

Notes
- A free site must be kept alive: the Web tab has a button *Run until 3 months from today*; press it every few months.
- The client account (`client` / `Client@123`) is view-only and is shown on the login page so anyone can look around.
  The manager and site passwords are the ones you put in the WSGI file; they are not in GitHub.
- The map pictures, place search and ground levels are fetched by the visitor's browser (OpenStreetMap, Open-Meteo),
  so they work the same online.
