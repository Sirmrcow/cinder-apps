# Cinder OS App Store

Apps here are listed in the App Store inside Cinder OS. Every one has passed an
automatic check and a review by hand.

## Submit an app

Open [Submit an app](../../issues/new?template=submit-app.yml), fill in the form and
attach a zip holding your `ID.BIP`. The name, description, version and developer are
read from the package, so set them in `bip.xml` first.

From a terminal, upload the zip to a release of your own repo and put that link in the
Package field instead:

```
gh release create v1.0.0 ID.zip
gh issue create --repo Sirmrcow/cinder-apps --label submission --title "Submit: Name" --body-file form.md
```

1. The **Check submission** workflow reads the package the same way Cinder's loader
   does and comments with what it found. It labels the issue `ready for review` or
   `needs changes`. Editing the issue runs it again.
2. The maintainer tries the app. Adding the `approved` label publishes it: the
   **Publish approved app** workflow copies the package to `apps/ID/`, rebuilds the
   catalogs, commits, and closes the issue. Only the repository owner's label counts.

To update an app, submit again from the same GitHub account with the same id and a
higher version.

## What's in this repository

| Path | Contents |
| --- | --- |
| `apps/ID/ID.BIP` | The published package |
| `apps/ID/app.json` | Its details, SHA-256, source link and submitter |
| `catalog.json` | Every app, for the website |
| `catalog.txt` | Every app, for Cinder's App Store: `ID\|Name\|Version\|Developer\|Size\|SHA-256\|Path\|Description` after a `CINDER-CATALOG 1` line |
| `scripts/review.py` | The check, publish and catalog steps |

Cinder downloads `catalog.txt` and packages from
`https://raw.githubusercontent.com/Sirmrcow/cinder-apps/main/`, and checks each
package's SHA-256 before installing it.

## Remove an app

Run `git rm -r apps/ID`, then `python scripts/review.py catalog`, and commit.

## One-time setup

Create the labels `submission`, `ready for review`, `needs changes`, `approved` and
`published`:

```sh
for l in submission "ready for review" "needs changes" approved published; do gh label create "$l" --repo Sirmrcow/cinder-apps; done
```
