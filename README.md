# Bojan Studio
1. Neues Repository: https://github.com/new
2. Alle Dateien aus diesem Ordner hochladen ("uploading an existing file"), auch den Ordner static.
3. https://dashboard.render.com → New → Web Service → Repository wählen → Docker, Root Directory leer.
4. Instanz mit mindestens 2 GB RAM wählen (kostet Geld).
5. Environment: APP_PASSWORD = dein Passwort (Benutzername beim Login egal).

API-Schlüssel: keine. Optional: WHISPER_MODEL, MAX_MB, MAX_MIN.
Tests: pip install -r requirements.txt pytest httpx && pytest
