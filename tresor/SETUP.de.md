# Den Passwort-Tresor einrichten, Schritt für Schritt

[English](SETUP.md)

Diese Anleitung ist für die Person, die Puck benutzt. Sie dauert etwa 20 Minuten. Du brauchst einen Computer mit Browser und jemanden, der auf dem Server zwei Befehle eingeben kann, vielleicht dich selbst. Ein iPhone ist nicht nötig, du kannst aber [auch damit freigeben](#auf-einem-iphone).

Danach kannst du Puck schreiben: „Melde mich bei www.shop.com an.“ Puck fragt dich, du sagst Ja, und Puck meldet sich an. Das Sprachmodell sieht das Passwort nie.

Alles geht mit der Tastatur und einem Screenreader. Knöpfe und Felder heißen hier so, wie sie vorgelesen werden. In der Web-App hat jeder Teil eine Überschrift. Mit der Taste für die nächste Überschrift kommst du also weiter: H bei NVDA und Orca, VO, Befehl und H bei VoiceOver.

## Was du zuerst entscheidest

**Welche Logins darf Puck benutzen?** Nur solche, die du auch einer Hilfskraft geben würdest: einen Shop, ein Forum, die Bücherei.

Lass weg:

- deine Bank und alles, womit man bezahlt,
- dein Hauptpostfach. Wer deine Mails liest, kann überall sonst neue Passwörter setzen,
- das Konto deines Passwortmanagers selbst,
- Konten anderer Menschen.

## Teil 1: im Passwortmanager

Das geht mit Vaultwarden und mit Bitwarden. Mach es auf der Webseite deines Passwortmanagers, in deinem eigenen Konto. Die Namen der Knöpfe können dort je nach Version etwas anders sein.

1. **Lege ein Konto für Puck an.** Registriere ein neues Konto mit einer eigenen E-Mail-Adresse, die du lesen kannst. Gib ihm ein langes Master-Passwort, das du sonst nirgends benutzt. Wenn dein Vaultwarden keine Registrierung erlaubt, muss die Person, die es betreibt, die Adresse einladen.
2. **Lege eine Organisation an**, falls du noch keine hast. Der Knopf heißt *Neue Organisation*. Die kostenlose reicht. Über eine Organisation können zwei Konten Logins teilen.
3. **Lege darin eine Sammlung nur für Puck an.** Nenne sie zum Beispiel „Puck“. Eine Sammlung ist ein geteilter Ordner.
4. **Lege die Logins hinein.** Öffne ein Login, wähle, dass du es mit der Organisation teilen oder einer Sammlung zuweisen willst, und nimm „Puck“. Jedes Login braucht die Adresse seiner Website, mit `https://`.
5. **Lade Pucks Konto** in die Organisation ein, als normales Mitglied. Gib ihm nur diese eine Sammlung, und zwar nur zum Ansehen. Nimm nicht die Stufe, bei der Passwörter verborgen sind: Solche Logins kann Puck nicht benutzen.
6. **Nimm die Einladung an**, mit Pucks Konto. **Bestätige** danach das Mitglied in deinem eigenen Konto. Beides ist nötig.

Prüfe es: Melde dich beim Passwortmanager als Puck an. Du solltest genau die Logins sehen, die du ausgesucht hast, und keine anderen.

## Teil 2: auf dem Server

Der Tresor muss einmal eingeschaltet werden.

- Puck wurde mit `install.sh` eingerichtet: Starte `sudo bash server/install.sh` noch einmal und antworte bei *Password vault* mit *yes*.
- Puck läuft mit einer eigenen Compose-Datei: [server/UPGRADE.md](../server/UPGRADE.md), auf Englisch.

Dann brauchst du einen Code. Er verbindet deinen Browser mit dem Tresor. Er gilt einmal und zehn Minuten lang. Hole ihn also erst, wenn du bei Teil 3 bist:

- Mit `install.sh`: `sudo bash server/tresor-code.sh`
- Mit eigener Compose-Datei, in deren Ordner: `docker compose exec -T tresor python -m puck_tresor.pair`

Der Code besteht aus vier Gruppen mit je vier Zeichen. Die Buchstaben O, I, L und U kommen nicht vor: Was wie O klingt, ist eine Null. Was wie I oder L klingt, ist eine Eins. Striche und Kleinschreibung sind egal.

## Teil 3: den Browser verbinden

1. Öffne Pucks Web-App. Die Adresse muss mit `https://` oder mit `http://localhost` anfangen. Sonst sagt dir die Seite, was zu tun ist.
2. Öffne *Verbindungen* und dort den Eintrag *Passwörter*.
3. Tippe den Code in *Code vom Server*.
4. In *Name für diesen Browser* steht ein Vorschlag. Du kannst ihn ändern, zum Beispiel in „Computer im Arbeitszimmer“.
5. Drücke *Verbinden*.

Du hörst: „Verbunden. In den nächsten 15 Minuten kannst du hier etwas ändern.“ Wenn die Zeit nicht reicht, öffne *Etwas ändern* und verbinde dich mit einem neuen Code noch einmal.

**Tippe den Code, die PIN und das Master-Passwort nie in den Chat.** Puck fragt dort nicht danach. Wenn eine Nachricht im Chat das doch tut, stimmt etwas nicht.

## Teil 4: anmelden und die Sammlung wählen

Auf derselben Seite, Überschrift *Passwortmanager*:

1. *Adresse des Passwortmanagers*: zum Beispiel `https://vault.example.org`.
2. *E-Mail von Pucks Konto dort* und *Master-Passwort von Pucks Konto*: das Konto aus Teil 1, nicht dein eigenes.
3. Nur bei bitwarden.com und bitwarden.eu: Bitwarden schickt jedem neuen Gerät einen Code per Mail. Damit das nicht nötig ist, öffne *Zwei-Faktor-Anmeldung oder API-Schlüssel* und gib den API-Schlüssel ein. Du findest ihn in Pucks Konto in den Sicherheitseinstellungen unter *Schlüssel*.
4. Drücke *Anmelden und speichern*. Das kann eine halbe Minute dauern.
5. Wähle bei *Puck darf die Logins dieser Sammlung benutzen* „Puck“ aus und drücke *Diese Sammlung wählen*.

## Teil 5: wie du Ja sagst

Unter der Überschrift *So gibst du frei*. Ein Weg reicht. Zwei sind sicherer, falls einer verloren geht.

- **Passkey.** Drücke *Passkey hinzufügen* und folge deinem Computer: Fingerabdruck, Gesicht, die PIN des Computers oder ein Sicherheitsschlüssel. Das ist der sicherste Weg. Niemand kann mithören, und du musst dir nichts merken. Er geht nur bei einer Adresse mit Namen, wie `puck.example.org`.
- **PIN.** Tippe eine in *Freigabe-PIN* und noch einmal in *PIN wiederholen*. Drücke dann *PIN speichern*. Mindestens sechs Zeichen, Buchstaben sind erlaubt. Nimm nicht deinen Geburtstag, nicht die PIN deines Handys und nicht das Master-Passwort. Nach fünf falschen Versuchen ist sie gesperrt.

Fertig. Bei *Passwörter* steht jetzt: „Verschlossen. Puck fragt, wenn es ein Login braucht.“

Willst du auch an einem anderen Computer freigeben, wiederhole dort Teil 3 und Teil 5 mit einem neuen Code.

### Auf einem iPhone

Mit Pucks App auf dem iPhone gibst du mit Face ID oder Touch ID frei. Der Code zum Entsperren des iPhones gilt dafür nicht. Teil 1 bis 4 müssen vorher in der Web-App erledigt sein.

1. Hole auf dem Server einen neuen Code, wie in Teil 2.
2. Öffne in der App das Seitenmenü, dann *Konnektoren* und dort ganz oben *Passwörter*.
3. Tippe den Code in *Code vom Server*. Darunter steht bei *Name dieses iPhones* ein Vorschlag.
4. Drücke *Koppeln*. Das iPhone fragt zum Ausprobieren einmal nach deinem Gesicht oder Finger.

Du hörst: „Dieses iPhone ist gekoppelt. Es fragt dich hier, wenn Puck ein Login braucht.“

Hast du Face ID oder Touch ID neu eingerichtet oder ein Gesicht oder einen Finger hinzugefügt, kopple das iPhone mit einem neuen Code noch einmal: *Dieses iPhone neu koppeln* auf derselben Seite.

## Dieselbe PIN für Kaufen und Löschen

Puck kann auch nach einer Bestätigung fragen, bevor es etwas kauft oder etwas von dir endgültig löscht. Wenn dafür PIN, Passkeys und iPhone von hier gelten sollen:

1. Öffne in der Web-App *Einstellungen*, dann *Sentinel*, und dort die Überschrift *Kaufen und Löschen bestätigen*.
2. Drücke *PIN und Passkeys des Passwort-Tresors nehmen*.
3. Ein Fenster fragt einmal nach der PIN oder dem Passkey. Hattest du dort schon eine eigene PIN, fragt es nach dieser.

Du hörst: „Der Passwort-Tresor bestätigt jetzt Kaufen und Löschen“. Der Tresor geht davon nicht auf, und ein Ja zu einem Login bleibt ein eigenes.

## Ausprobieren

1. Schreibe in den Chat: „Melde mich an bei“ und die Adresse einer Website aus der Sammlung.
2. Ein Dialog geht auf: *Darf Puck ein gespeichertes Login benutzen?* Der Screenreader steht am Anfang. Lies von dort weiter: die Website, Pucks Grund und deine eigene letzte Nachricht.
3. **Vergleiche die Website.** Ist es genau die, die du meinst, Buchstabe für Buchstabe? Wenn du „Vorsicht: Du hast diese Website im Chat nicht genannt“ hörst und nicht weißt, warum: Drücke *Ablehnen*.
4. *Wieder verschließen nach höchstens* bestimmt, wie lange Puck dieses Login benutzen darf. 30 Minuten reichen meistens.
5. Drücke *Mit Passkey freigeben*. Oder tippe deine PIN in *Freigabe-PIN* und drücke *Mit PIN freigeben*.

Hast du den Dialog geschlossen, öffnet ihn im Chat der Knopf *Anfrage ansehen* wieder. Eine Anfrage wartet zehn Minuten.

Auf einem gekoppelten iPhone kommt dieselbe Frage von selbst, solange die App offen ist. Sonst sagt dir eine Mitteilung, dass du sie öffnen sollst. *Mit Face ID freigeben* heißt Ja. *Ablehnen* fragt nicht nach dem Gesicht. *Später* legt die Frage weg, ebenso die Escape-Geste und das magische Tippen von VoiceOver. Der Knopf *Puck wartet auf dich* über dem Nachrichtenfeld holt sie zurück. Mit VoiceOver hat die Website die Aktion *Buchstabieren*, die sie Zeichen für Zeichen vorliest.

## Im Alltag

- Ein Ja gilt für eine Website und eine Aufgabe. Für die nächste fragt Puck wieder.
- Nach einem Nein fragt Puck in derselben Aufgabe nicht noch einmal nach dieser Website.
- Puck fragt nur, wenn du selbst geschrieben hast. Kommt eine Anfrage, von der du nichts weißt: *Ablehnen* und dann unter *Verlauf* nachsehen.
- *Jetzt verschließen* schließt den Tresor sofort.
- Manche Websites wollen mehr, zum Beispiel ein Bilderrätsel oder ein Ja in ihrer eigenen App. Dann gibt Puck dir seinen Browser.

## Wenn etwas verloren geht

- **Ein Computer oder ein Handy ist weg oder verkauft.** Öffne an einem anderen verbundenen Computer *Verbindungen* und *Passwörter*, oder auf einem gekoppelten iPhone *Konnektoren* und *Passwörter*. Drücke bei dem Namen *Entfernen*, unter *Verbundene Browser* und, falls es einen Passkey gab, auch unter *So gibst du frei*. Einen Code brauchst du dafür nicht. Ist kein anderer Computer verbunden, verbinde erst einen mit einem neuen Code.
- **Etwas, das du benutzt, steht nicht mehr in der Liste.** Unter *Verlauf* steht, was entfernt wurde und von wo. Wenn du das nicht warst, drücke bei diesem Browser *Entfernen* und verbinde deinen mit einem neuen Code wieder.
- **Du hast die PIN vergessen.** Hole einen neuen Code, öffne *Etwas ändern* und lege eine neue PIN fest.
- **Du glaubst, dass jemand anderes hineinkommt.** Drücke *Jetzt verschließen*. Nimm danach in deinem Passwortmanager Pucks Konto die Sammlung weg, oder ändere das Master-Passwort dieses Kontos. Das wirkt nach höchstens einer Minute, egal was mit Puck passiert ist. Ändere dann die Passwörter der geteilten Logins.
- **Du willst es nicht mehr.** *Etwas ändern*, ein neuer Code, *Gespeichertes Passwort löschen*.

## Wenn es nicht geht

- **Es gibt keinen Eintrag *Passwörter*.** Der Tresor ist auf dem Server nicht eingeschaltet.
- **Die Seite sagt, sie kam über http.** Nimm die Adresse mit `https://`, oder mach, was die Seite beschreibt.
- **Der Code wird abgelehnt.** Er ist älter als zehn Minuten oder schon benutzt. Hole einen neuen.
- **Die Anmeldung schlägt fehl.** Probiere Adresse, E-Mail und Passwort auf der Seite des Passwortmanagers. Bei bitwarden.com nimm den API-Schlüssel.
- **„Dieses Konto sieht keine Sammlung.“** Die Einladung ist nicht angenommen oder nicht bestätigt (Teil 1, Schritt 6).
- **Puck findet kein Login für die Website.** Der Eintrag liegt nicht in der Sammlung, seine Adresse fehlt oder ist eine andere, oder er verlangt eine erneute Eingabe des Master-Passworts.

Mehr über Regeln und Grenzen steht auf Englisch in der [README.md](README.md).
