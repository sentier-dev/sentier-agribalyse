# Working on sentier-agribalyse

## The site frame is shared

The site is built from files that this repository takes from sentier-bafu. They are listed,
with their checksums and the commit they come from, in `site/shared.json`. Among them are
`site/style.css`, `scripts/sitebuild/`, `scripts/build_site.py`, `scripts/community.py`,
`scripts/intake.py` and `scripts/check_frame.py`. Every Sentier site is built from the same
frame, so these files are copies here.

- Never edit a shared file in this repository. A change goes to sentier-bafu
  (https://github.com/sentier-dev/sentier-bafu) as a pull request; then take it again with
  `python3 scripts/shared_files.py take <checkout of sentier-bafu> --commit <commit>`.
  `python3 scripts/shared_files.py check` fails when a copy differs, and runs in CI.
- What is this site's own lives in `site/config.json` (names, the index colour, pages,
  navigation) and in the pages under `site/`. A rule of its own for the look goes in a
  style sheet of its own, loaded after the shared one, and never touches the frame.
- Every Sentier site is light only: no dark page.
- `scripts/check_frame.py _site` checks the frame on the built site and runs in CI. If it
  fails, the frame was lost: put it back. Never loosen the check to make a change pass.
  Why the frame is as it is: sentier-bafu `site/README.md`, "Why the frame is as it is".
