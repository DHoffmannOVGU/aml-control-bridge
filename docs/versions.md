# Versions: diff, merge and Git

A line diff of two versions of an `.aml` file is mostly XML noise: a renamed element is a
changed line full of IDs, a moved element is a large delete and a large add, a re-indented
file changes every line. And Git's line merge either stops with conflict markers inside the
XML or, worse, combines lines into a file no tool can read. amlbridge compares and merges the
**model** instead.

## Commands

```
amlbridge diff FILE                    the working copy against the last commit
amlbridge diff FILE --rev REV          the working copy against a commit
amlbridge diff OLD NEW                 two files; each may be REV:PATH (a file as of a commit)
           [--json] [--color auto|always|never] [--exit-code] [--stdin]
amlbridge merge BASE OURS THEIRS [-o OUT] [--prefer ours|theirs] [--path NAME]
amlbridge git setup [--global] [--no-merge] [--amlt]
amlbridge git textconv FILE
```

All read `.aml` and `.amlt` (an `.amlt` project with part files is read as a whole, also at a
commit). `diff` lists changes grouped by the element or class they belong to:

| Sign | Change |
|---|---|
| `+` / `-` | element, interface, link, attribute, class or library added / removed (with what it holds) |
| `~` | renamed; value of an attribute changed; any other property changed (class, role, unit, link end, ...) |
| `>` | moved to another parent |
| `!` | a link end that points to nothing any more; an unresolved merge conflict in the file |

Layout, order of children and comments are not changes. `--json` gives the same list with
lines in both versions, for editors.

## How objects are matched

1. By ID, where an ID is unique in both versions.
2. Otherwise by kind and name under the matched parent (classes and attributes have no ID; some
   tools give new IDs on every export). If the IDs differ, that is reported ("ID changed"),
   because links to the old ID break. Between two AMLT texts this is not reported, because
   unpinned AMLT IDs are derived from paths (see `amlbridge ids`).
3. Otherwise, a removed and an added object of the same kind under the same parent, with the
   same class or role and the same children, are one object renamed.

## Merge

`merge` applies the changes from BASE to THEIRS onto OURS, object by object. Changes to
different objects, or to different values of one object, combine. A conflict is:

- the same value changed to two different values;
- an object renamed, or moved, two different ways;
- an object removed on one side and changed (anywhere inside) on the other;
- something added under an object the other side removed;
- after the merge: a link end that points to nothing, an ID used twice.

A conflict keeps OURS (`--prefer theirs`: THEIRS), is printed, gives exit code 1, and is marked
in the result by an XML comment `CONFLICT (amlbridge merge): ...` next to the object, so the
file stays valid. File header values every tool rewrites (`AdditionalInformation`,
`SourceDocumentInformation`) are not conflicts; OURS is kept. The result keeps OURS' layout
(indentation, line endings, BOM).

## Git

`amlbridge git setup` (in a repository) configures:

- `diff.aml.textconv`: `git diff`, `git log -p` and `git show` show `.aml` files as AMLT text
  (`amlbridge git textconv`; a file that cannot be converted is shown as it is);
- `merge.aml.driver`: `git merge`, `rebase` and `cherry-pick` merge `.aml` files with
  `amlbridge merge`;
- a line `*.aml diff=aml merge=aml` in `.gitattributes`. Commit it. The two settings live in
  `.git/config` (or `--global`), so each clone runs `amlbridge git setup` once; without it
  Git falls back to its line diff and merge.

The drivers start amlbridge with the Python that ran the setup, so they work without PATH
setup. `.amlt` files are text and Git's line merge of them is usually fine; `--amlt` also
merges single-file `.amlt` models by element. Hosting sites (GitHub, GitLab) do not run
textconv drivers; review `.aml` changes there with `amlbridge diff` output, or keep `.amlt`
in the repository.

## Editor

AML Workbench: **AML: Show model changes since the last commit**, **...since an earlier
commit...**, **AML: Compare two models**, **AML: Set up Git for AML files**. The panel groups
the changes, filters them, opens either version at a change, and opens the editor's diff of
the AMLT text of both versions ("Text diff (AMLT)").

Try it: [examples/versions](../examples/versions/README.md).
