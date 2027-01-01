# The desktop app

`desktop/` is the [desktop app](../docs/desktop.md): an Electron window for the web app of a person's own
server, and a helper that carries out single steps on the computer when its owner switches it on. Puck
thinks on the server. What is planned is in [docs/desktop-thin.md](../docs/desktop-thin.md).

```
desktop/src/thin/                   the app: window, pages of its own, settings, notifications, helper, PIN
desktop/resources/thin/             those pages
desktop/electron-builder.thin.yml   the preview, puck-preview
desktop/electron-builder.release.yml  the packages of a release, puck-app
desktop/tests/                      npm test; tests/thin/ drives the real window
desktop/mac/computer-use/           a Swift app that holds the permissions for screen and input on a Mac; not built
                                    or shipped today, kept for the hands the app is to get
```

Node 22 or newer:

```sh
cd harness/desktop
npm ci && npm run typecheck && npm test
npm start              # the app from the source; the helper needs its program, see below
npm run check:thin     # the real window against throwaway servers, under Xvfb
```

The helper is the Python module `nanomuse/helper/`, made into one program by
`python scripts/desktop-app/build-helper.py`. `release/linux-preview.sh` builds all of it and installs the
preview; the packages of a release are in [release/README.md](../release/README.md).

Up to 1.1.0 there was a plugin for DeepSeek Harness here, and an app that carried it with an agent of its
own. Both are in the tag [`v1.1.0`](https://github.com/FelixSteindorff/PuckAgent/tree/v1.1.0/harness).
