# werkbank

Gemeinsame Werkzeuge und Regeln der App-Repos (öffentlich, MIT). Die Regeln stehen in
`STANDARD.md`, die Benutzung in `README.md`.

- `bin/werkbank` ist der Einstieg, die Funktionen liegen in `lib/`. Projekte arbeiten mit einer Kopie in `tool/werkbank/`: Änderungen immer hier, dann `./install.sh <repo>` und ein PR im Projekt.
- Vor jedem Push wie die CI: `shellcheck -x bin/werkbank lib/common.sh install.sh test/run.sh werkbank.conf.example` und `test/run.sh`.
- Muss mit der Bash 3.2 von macOS laufen. Python nur mit der Standardbibliothek.
- Neue Befehle bekommen einen Test in `test/run.sh` und einen Satz in `STANDARD.md`.
- Öffentlich: keine Schlüssel und Adressen. Texte und Commits deutsch, Ausgaben und Kommentare im Code englisch.
