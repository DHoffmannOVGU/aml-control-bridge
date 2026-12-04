# Versions: compare and merge AML models in Git

A small repository in which two engineers changed the same `.aml` file on two branches.
It shows what Git does with AutomationML files by itself, and what it does once
`amlbridge git setup` has taught it about them.

```bash
python examples/versions/make_demo.py ~/aml-versions-demo
cd ~/aml-versions-demo
```

| Branch | Change to `packaging-cell.aml` |
|---|---|
| `main` | Outfeed 100 mm longer, camera `Inspection` renamed `QualityCamera`, a buffer conveyor added |
| `electrics` | a label printer added, a second IO module `IO2` in the cabinet, a link from it to the camera trigger, more gripper force |
| `lengths` | the Outfeed length set as well, to another value |

## 1. What changed, in model terms

```bash
git diff HEAD~1 --stat                 # Git counts XML lines
amlbridge diff packaging-cell.aml --rev HEAD~1
```

```
PackagingLine/Cell1
  ~ renamed Inspection -> QualityCamera
  + added element Buffer (PackagingCellClasses/Conveyor) with 2 interfaces
PackagingLine/Cell1/Outfeed
  ~ Length = 800 -> 900 mm
```

`amlbridge diff OLD NEW` compares any two files; either may be `REV:PATH`, a file as of a commit.
In the editor: **AML: Show model changes since the last commit** (button in the editor title,
right click in the Explorer or on a changed file in Source Control), **...since an earlier
commit...**, and **AML: Compare two models** (select two files in the Explorer).

## 2. Merge without and with setup

```bash
git merge electrics        # plain Git: CONFLICT, XML conflict markers in the file
git merge --abort

amlbridge git setup        # or in the editor: "AML: Set up Git for AML files"
git add .gitattributes && git commit -m "AML diffs and merge"
git merge electrics        # merged by element: label printer, IO2, link, force, all kept
git show                   # git now shows .aml changes as AMLT text
```

The link that `electrics` added to the camera still points to it after the merge, although
`main` renamed the camera: links name IDs, and the merge works on IDs.

## 3. A real conflict

```bash
git merge lengths
```

Both branches changed the Outfeed length (900 and 1000). The merge lists the conflict,
keeps `main`'s value and puts a comment next to the attribute in the file:

```xml
<!-- CONFLICT (amlbridge merge): PackagingLine/Cell1/Outfeed/Length: Value changed both ways (base 800, ours 900, theirs 1000). The file holds ours. Resolve, then remove this comment. -->
```

The file stays valid CAEX. "Show model changes" lists unresolved conflicts at the top.
Set the value you want, remove the comment, `git add packaging-cell.aml`, `git commit`.
