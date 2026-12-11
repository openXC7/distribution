# Release actions (local copies)

The four composite actions in this directory are copies of the
ones in [`fpgawars/apio-workflows`](https://github.com/fpgawars/apio-workflows)
(`.github/actions/<name>/action.yaml`), taken at commit
`803d7c73a7302823ec8106a237b7b7fe641ecbbe` (2026-09-30), verbatim but for the
changes described below:

| Action | Used by | What it does |
|---|---|---|
| `get-release-and-package-tags` | `build-upstream-nightly` (`resolve`) | Today's UTC date as `YYYY-MM-DD` and `YYYYMMDD` |
| `ensure-no-conflicting-release` | `build-pre-release` (`prepare`, `pre-release`), `build-upstream-nightly` (`resolve`, `pre-release`) | Fails on a same-tag stable release; deletes a same-tag pre-release unless `just-check` |
| `cleanup-old-prereleases` | `build-upstream-nightly` (`pre-release`) | Keeps the newest 5 pre-releases of ONE release line (a constant of the action), deletes the rest with their tags. **Local changes**: the `tag-prefix` input, the dated line refused, the list read page by page |
| `create-pre-release` | `build-pre-release`, `build-upstream-nightly` (`pre-release`) | Creates the dated pre-release (never latest) with the given body and assets |

**Local changes**, all in `cleanup-old-prereleases`
(`tests/test_cleanup_prereleases.py` runs its step against a fake `gh`; a
refresh of this action has to carry them over):

1. It takes a `tag-prefix` input and counts and deletes only the
   pre-releases whose tag is `<tag-prefix>YYYY-MM-DD`. This repository
   publishes two lines of releases, the dated tags and the upstream nightly
   (`upstream-YYYY-MM-DD`): the original counts every pre-release together,
   so five upstream nightlies would delete the dated pre-releases.
2. The input is required and an empty one, the dated line, is refused: the
   dated line keeps every release, as YosysHQ keeps every oss-cad-suite
   release (README.md, Which release).
3. It lists releases with `gh api --paginate`, every page: the original's
   `gh release list --limit 1000` stops at a thousand, and the dated line,
   never pruned, grows by about one release a day.

They are copied, not referenced, so that no workflow of this repository
depends on another repository's `main`: the release pipeline builds the
same way whatever happens elsewhere. None of them assumes anything about
the repository that runs it (no organisation name, no asset prefix). A local action is a file of the checked-out
tree: every job that runs one checks the repository out first, and
`scripts/check-workflows.py` enforces that, and the inputs each step passes.

To refresh them, fetch each file again at a newer commit and update the sha
above:

```
gh api repos/fpgawars/apio-workflows/contents/.github/actions/<name>/action.yaml?ref=<sha> \
  --jq .content | base64 -d > .github/actions/<name>/action.yaml
```

License: `fpgawars/apio-workflows` is GPL-3.0, the same license as this
repository (`LICENSE` at the root).
