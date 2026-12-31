Puck for Linux (x64)

A window for the web app of your own Puck server. You need a server first:
https://github.com/FelixSteindorff/PuckAgent

Start it

1. Unpack the archive to a place where it can stay, your home folder for example.
2. Open a terminal in the unpacked folder and enter: ./puck-app

The first page asks for the sign-in link or the address of your server.

Menu entry

In the same folder enter: ./menu-entry.sh
Puck then stands in the menu of your desktop. The entry leads to this folder, so run
the command again after you moved it or unpacked a newer version.
To take the entry away again: ./menu-entry.sh --remove

If the window does not open

Ubuntu 24.04 and newer do not let a program from an archive set up its own protection
("SUID sandbox helper" in the terminal). Use the .deb there, on Fedora the .rpm.

Settings are in ~/.config/puck-app. They stay when you delete this folder.


Puck für Linux (x64)

Ein Fenster für die Web-App deines eigenen Puck-Servers. Zuerst brauchst du den Server:
https://github.com/FelixSteindorff/PuckAgent

Starten

1. Entpacke das Archiv an einen Ort, an dem es bleiben kann, zum Beispiel in deinen
   persönlichen Ordner.
2. Öffne ein Terminal im entpackten Ordner und gib ein: ./puck-app

Die erste Seite fragt nach dem Anmeldelink oder der Adresse deines Servers.

Menüeintrag

Gib im selben Ordner ein: ./menu-entry.sh
Puck steht danach im Menü deines Desktops. Der Eintrag führt zu diesem Ordner. Gib den
Befehl also noch einmal ein, wenn du ihn verschoben oder eine neuere Version entpackt hast.
Den Eintrag wieder entfernen: ./menu-entry.sh --remove

Wenn sich kein Fenster öffnet

Ubuntu ab 24.04 lässt ein Programm aus einem Archiv seinen eigenen Schutz nicht einrichten
(im Terminal steht dann "SUID sandbox helper"). Nimm dort das .deb, unter Fedora das .rpm.

Die Einstellungen liegen in ~/.config/puck-app. Sie bleiben, wenn du diesen Ordner löschst.
