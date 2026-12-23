---
category: editing
description: To generate a line number automatically after every carriage return
keywords: ['auto', 'command', 'for', 'if', 'input', 'line', 'next', 'number', 'print', 'put']
syntax: AUTO [<line number>[,<increment>]]
title: AUTO
type: statement
---

# AUTO

## Syntax

```basic
AUTO [<line number>[,<increment>]]
```

## Purpose

To generate a line number automatically after every carriage return.

## Remarks

By default, `AUTO` starts at line 10 and adds 10 for each new line.
Use `AUTO .` to start at the current line.
A comma without an increment reuses the last increment. For example, after `AUTO 100,5`, `AUTO 200,` gives 200, 205 and 210.

An asterisk marks an existing line. New text replaces that line.
In the Python CLI, press Enter on an empty line or press Ctrl+C to exit.
The CLI keeps the old line in both cases.
On the original interpreter, Enter alone keeps the old line and advances to the next number.
Press Ctrl+C to exit.

## Example

```basic
AUTO 100,50
REM Generates line numbers 100, 150, 200, etc.

AUTO
REM Generates line numbers 10, 20, 30, 40, etc.
```

## See Also
- [DELETE](delete.md) - To delete program lines
- [EDIT](edit.md) - To enter Edit Mode at the specified line
- [LIST](list.md) - To list all or part of the program currently in memory at the terminal
- [LLIST](llist.md) - To list all or part of the program currently in memory at the line printer
- [RENUM](renum.md) - Renumber program lines and update line references
