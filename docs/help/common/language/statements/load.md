---
category: file-management
description: To load a file from disk into memory
keywords: ['close', 'command', 'data', 'file', 'for', 'if', 'line', 'load', 'open', 'program']
syntax: LOAD <filename>[,R]
title: LOAD
type: statement
---

# LOAD

## Syntax

```basic
LOAD <filename>[,R]
```

**Versions:** Disk

## Purpose

To load a file from disk into memory.

## Remarks

<filename> is the name that was used when the file was SAVEd. (With CP/M, the default extension .BAS is supplied.)

`LOAD` replaces the current program and clears its variables. Add `,R` to start the new program.
Text programs close the open data files in both cases.
The original interpreter can keep files open with `,R` for a tokenized program.

The Python CLI accepts text programs. A missing file or an unsupported binary header leaves the old program intact.
If the reader stops at a bad line in a text file, it keeps the lines before the error.

## Example

```basic
LOAD "STRTRK"
LOAD "STRTRK",R    'Load and run immediately
```

## See Also
- [KILL](kill.md) - To delete a file from disk
- [MERGE](merge.md) - To merge a specified disk file into the program currently in memory
- [NAME](name.md) - To change the name of a disk file
- [SAVE](save.md) - To save a program file on disk
