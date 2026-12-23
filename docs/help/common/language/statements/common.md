---
category: program-control
description: To pass variables to a CHAINed program
keywords: ['array', 'command', 'common', 'if', 'program', 'statement', 'variable']
syntax: COMMON <list of variables>
title: COMMON
type: statement
---

# COMMON

## Syntax

```basic
COMMON <list of variables>
```

**Versions:** Disk

## Purpose

To pass variables to a CHAINed program.

## Remarks

`CHAIN` checks the `COMMON` declarations in the source program unless you specify `ALL`.
A declaration can come after the `CHAIN` statement.
Supply `()` for an array. `A`, `A%` and `A()` can identify three different values.
Create the variables and arrays before the transfer.
A missing variable or a repeated scalar gives `Illegal function call` at the declaration.

## Example

```basic
10 DIM D(2):D(1)=42:G$="RED"
20 COMMON D(),G$
30 CHAIN "PROG3",100
```

## See Also
- [CHAIN](chain.md) - To call a program and pass variables to it from the current program
- [CLEAR](clear.md) - To set all numeric variables to zero and all string variables to null; and, optionally, 'to set the end of memory and the amount of stack space
- [CONT](cont.md) - To continue program execution after a Control-C has been typed, or a STOP or END statement has been executed
- [END](end.md) - To terminate program execution, close all files and return to command level
- [NEW](new.md) - To delete the program currently in memory and clear all variables
- [RUN](run.md) - Executes the current program or loads and runs a program from disk
- [STOP](stop.md) - To terminate program execution and return to command level
- [SYSTEM](system.md) - Exits MBASIC and returns to the operating system
