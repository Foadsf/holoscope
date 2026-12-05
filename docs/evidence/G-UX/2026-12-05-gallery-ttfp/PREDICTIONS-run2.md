# Run 2 predictions (committed before the run)

Run 2 is after the rebase onto main 1076c86. The photo is `photo_20261205-114814.png`, with every capture in the folder (the gallery lists them all on both builds). The busy grid is set up as in run 1 (`gallery_ttfp.py --busy`), with three trials per build from a force-stop. Times are from the app's log, measured from the tap's `open()`.

- **Before**: main 1076c86 with the two log lines only. In every trial whose log opens the named photo, its picture shows no sooner than 5000 ms.
- **After** (#67 head c00883e): in every trial, the first picture (thumbnail or preview) shows within 1000 ms, and the full image within 2000 ms. The external probe fires on its first poll, at 2.0 s or less.
- **Miss:** a trial outside these bounds is reported as a miss, with its numbers.
