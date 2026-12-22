# BIFROST — Shelter Information and Emergency Resource Coordination System

**Student/hackathon demonstration project.** The included shelter records and emergency information are fictional demo data. This project is not connected to emergency services and must not be used to make real-world evacuation or shelter decisions.

## Run locally on Windows

1. Install Python 3.12 (or a compatible Python version supported by the pinned Flask release).
2. Open Command Prompt in this project folder.
3. Create a local virtual environment:

   ```bat
   py -3.12 -m venv .venv
   ```

4. Activate it:

   ```bat
   .venv\Scripts\activate
   ```

5. Install the project dependencies:

   ```bat
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

6. Create your own local administrator account:

   ```bat
   python manage.py create-admin
   ```

   Choose a unique password. Do not send your password to teammates or put it in a file or GitHub.

7. Start the local demo:

   ```bat
   python app.py
   ```

8. Open `http://127.0.0.1:5000/` in your browser. Keep the terminal window open while using the app. Press `Ctrl+C` in the terminal to stop it.

On first startup, the app creates a local SQLite database, an uploads folder, and a local `.flask_secret` file. Those are machine-specific runtime files and are intentionally excluded from Git.

## Working with a hackathon teammate

- Share this cleaned ZIP privately, or use a **private** GitHub repository and invite only the teammate(s) who need access.
- Each teammate should create their own virtual environment, database, secret key, and administrator account using the steps above.
- Do not send your personal `shelters.db`, `.flask_secret`, `.venv`, `.git` folder, or uploaded evidence photos.
- Use pull requests or review changes together before merging them.

## Important limitations

- This is a local demonstration build, not a production service.
- The built-in Flask development server is not suitable for public hosting. Use a production WSGI server and HTTPS before any deployment.
- Login and public-report rate limits are in process memory and do not provide production-grade protection against distributed abuse.
- Upload validation currently uses filename extension, file signature, and size checks. A production release should decode and re-encode allowed images with a maintained image library, enforce pixel limits, and store uploads outside the web root.
- Before internet deployment, complete the remaining items in `docs/SECURITY_REVIEW.md`.
