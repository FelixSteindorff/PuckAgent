# Puck

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../assets/brand/puck/Puck-Logo-auf-dunkel.svg">
  <img src="../../assets/brand/puck/Puck-Logo-auf-hell.svg" alt="" width="294" height="100">
</picture>

Puck ist ein persönlicher Agent, der auf deinem eigenen Rechner läuft. Er denkt mit, verfolgt Ziele und Routinen, füllt einen Feed mit Fundstücken und ist auf allen Geräten derselbe: im Browser, auf dem iPhone und unter Linux. Grundlage ist [nanoMuse](https://github.com/nano-muse/nanoMuse).

## Server einrichten

Du brauchst eine virtuelle Maschine mit Debian 13 oder einem aktuellen Ubuntu, 2 Kernen, 4 GB Arbeitsspeicher und 20 GB Platz, dazu Zugang zu einem Sprachmodell.

```sh
sudo apt install -y git
git clone https://github.com/FelixSteindorff/PuckAgent.git
cd PuckAgent
sudo bash server/install.sh
```

Das Skript fragt nach E-Mail-Adresse, Modell und, falls vorhanden, einer Domain. Am Ende nennt es den Link zur Web-App und die Serveradresse für die Apps.

## Mail und Kalender

In der Web-App unter Einstellungen, Verbindungen. Mail und Kalender brauchen Adresse und ein App-Passwort des Anbieters. Bekannt sind unter anderem iCloud, Gmail, GMX, WEB.DE, T-Online, mailbox.org, Fastmail und Nextcloud. Termine kann Puck lesen, anlegen, ändern und löschen, die letzten Änderungen lassen sich zurücknehmen. Vor dem Löschen und vor dem Senden fragt er.

## Apps

- Linux: `release/linux-app.sh 1.0.12-1` baut die App und richtet sie für dich ein.
- iPhone: selbst bauen mit Xcode und eigenem Apple-Entwicklerkonto, siehe [release/README.md](../../release/README.md).

In jeder App zuerst die Serveradresse eintragen, dann mit E-Mail-Adresse und Code anmelden.

Mitmachen ist willkommen, auf Deutsch oder Englisch. Lizenz: GPL-3.0-or-later.
