---
category: program-control
description: To call a program and pass variables to it from the current program
keywords: ['chain', 'command', 'file', 'for', 'function', 'if', 'line', 'number', 'open', 'program']
syntax: CHAIN [MERGE] <filename>[,[<line number exp>][,ALL][,DELETE<range>]]
title: CHAIN
type: statement
---

# CHAIN

## Syntax

```basic
CHAIN [MERGE] <filename>[,[<line number exp>][,ALL][,DELETE<range>]]
```

**Versions:** Disk

## Purpose

To call a program and pass variables to it from the current program.

## Remarks

The CHAIN statement loads and runs another BASIC program, optionally passing variables to it.

### Program and variables

- `MERGE` adds or replaces numbered lines in the current program. A plain `CHAIN` replaces the program.
- The CLI adds `.bas` if you omit the extension. The start line defaults to the first line.
- `ALL` passes all program variables and arrays. No `COMMON` statement is necessary.
- Without `ALL`, `CHAIN` passes only the scalars and arrays in `COMMON`.
- `DELETE` removes the specified lines before a merge. Both endpoints must exist.

A plain `CHAIN` resets the default variable types to single precision and the array base to zero.
It keeps the number of elements in each dimension of a shared array.
`CHAIN MERGE` keeps the default types and the array base.
The Python interpreter closes the data files when it starts the new text program.

## Example

```basic
10 REM Program 1 - PROG1.BAS
20 COMMON A, B$, C()
30 A = 100
40 B$ = "Hello from PROG1"
50 DIM C(10)
60 C(1) = 42
70 CHAIN "PROG2.BAS", 100
```

```basic
100 REM Program 2 - PROG2.BAS
110 COMMON A, B$, C()
120 PRINT "Value of A:"; A
130 PRINT "Value of B$:"; B$
140 PRINT "Value of C(1):"; C(1)
```

Output when running PROG1.BAS:
```
Value of A: 100
Value of B$: Hello from PROG1
Value of C(1): 42
```

## See Also
- [CLEAR](clear.md) - To set all numeric variables to zero and all string variables to null; and, optionally, to set the end of memory and the amount of stack space
- [COMMON](common.md) - To pass variables to a CHAINed program
- [CONT](cont.md) - To continue program execution after a Control-C has been typed, or a STOP or END statement has been executed
- [END](end.md) - To terminate program execution, close all files and return to command level
- [NEW](new.md) - To delete the program currently in memory and clear all variables
- [RUN](run.md) - Executes the current program or loads and runs a program from disk
- [STOP](stop.md) - To terminate program execution and return to command level (does not close files)
- [SYSTEM](system.md) - Exits MBASIC and returns to the operating system
