# Puck

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../assets/brand/puck/Puck-Logo-auf-dunkel.svg">
  <img src="../../assets/brand/puck/Puck-Logo-auf-hell.svg" alt="" width="294" height="100">
</picture>

Puck ist ein persönlicher Agent, der auf deinem eigenen Rechner läuft. Er denkt mit, verfolgt Ziele und Routinen, füllt einen Feed mit Fundstücken und ist auf allen Geräten derselbe: im Browser, auf dem iPhone und unter Linux. Grundlage ist [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12.

## Server einrichten

Du brauchst eine virtuelle Maschine mit Debian 13 oder einem aktuellen Ubuntu, 2 Kernen, 4 GB Arbeitsspeicher und 20 GB Platz, dazu Zugang zu einem Sprachmodell.

```sh
sudo apt install -y git
git clone https://github.com/FelixSteindorff/PuckAgent.git
cd PuckAgent
sudo bash server/install.sh
```

Das Skript fragt nach E-Mail-Adresse, Modell und, falls vorhanden, einer Domain. Für eine veröffentlichte Version lädt es fertige Images, für x64 und arm64; sonst baut es sie auf deinem Rechner. Am Ende nennt es den Link zur Web-App und die Serveradresse für die Apps.

## Mail und Kalender

In der Web-App unter Einstellungen, Verbindungen. Mail und Kalender brauchen Adresse und ein App-Passwort des Anbieters. Bekannt sind unter anderem iCloud, Gmail, GMX, WEB.DE, T-Online, mailbox.org, Fastmail und Nextcloud. Termine kann Puck lesen, anlegen, ändern und löschen, die letzten Änderungen lassen sich zurücknehmen. Vor dem Löschen und vor dem Senden fragt er.

## Apps

- Linux: ein Fenster für die Web-App. Ab 1.1.0 liegt es auf der [Seite der Veröffentlichung](https://github.com/FelixSteindorff/PuckAgent/releases/latest) als `.deb`, `.rpm` und Archiv für x64 ([Installation](../desktop.md#packages)). `release/linux-preview.sh` baut die App aus diesem Projekt und richtet sie für dich ein.
- iPhone: selbst bauen mit Xcode und eigenem Apple-Entwicklerkonto, siehe [release/README.md](../../release/README.md).
- Android: Der Code ist da, wird bisher aber nur automatisch gebaut und ist auf keinem echten Gerät ausprobiert.
- Windows und macOS: noch keine App. Die Web-App läuft dort im Browser.

In jeder App zuerst die Serveradresse eintragen, dann mit E-Mail-Adresse und Code anmelden.

## Versionen

Überall steht dieselbe Angabe, zum Beispiel „Puck 1.1.0, Build 18“. Die Version zählt x.y.z: x für einen großen Umbau, y für neue Funktionen, z nur für Fehlerbehebungen. Der Build zählt mit jeder Auslieferung um eins hoch und wird nie zurückgesetzt. Server, Web, Linux und iPhone tragen für denselben Stand dieselbe Nummer; wird ein Gerät ausgelassen, überspringt es sie.

Unter Einstellungen, Über stehen die Version dieses Geräts, die Fassung von nanoMuse, auf der Puck beruht, und die Versionen deiner anderen Geräte. Ist eines veraltet, steht dort auch, was zu tun ist. Die Linux-App meldet sich selbst, wenn eine neue Fassung installiert ist und die alte noch läuft.

Mitmachen ist willkommen, auf Deutsch oder Englisch. Lizenz: GPL-3.0-or-later.
