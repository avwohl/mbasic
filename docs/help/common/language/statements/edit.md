---
category: editing
description: To enter Edit Mode at the specified line
keywords: ['close', 'command', 'edit', 'error', 'execute', 'for', 'function', 'if', 'line', 'next']
syntax: EDIT <line number>
title: EDIT
type: statement
---

# EDIT

## Syntax

```basic
EDIT <line number>
```

## Purpose

To enter Edit Mode at the specified line.

## Remarks

The EDIT command enters the line editor for the specified line number, allowing you to modify an existing program line.

### Usage:
- If the specified line exists, it is displayed for editing
- If the line doesn't exist, an error is generated

### CLI editor

`EDIT .` selects the current line. A count repeats a command. For example, `3D` deletes three characters.

| Key | Effect |
| --- | --- |
| Space or Backspace | Move the cursor right or left. |
| `I` or `X` | Insert text here or at the end. Escape ends insertion. |
| `D` or `C` | Delete or replace characters. |
| `S` or `K` | Find the next occurrence of the character you type or delete up to it. |
| `H` | Delete the rest of the line and insert text. |
| `L` or `A` | Show the edited line or start again with the original line. |
| Enter or `E` | Accept the line. `E` skips the display of the remaining text. |
| `Q` | Quit without a change. |

Tk, curses and the web interface have full-screen editors.

## See Also
- [AUTO](auto.md) - To generate a line number automatically after every carriage return
- [DELETE](delete.md) - To delete program lines
- [LIST](list.md) - To list all or part of the program currently in memory at the terminal
- [LLIST](llist.md) - To list all or part of the program currently in memory at the line printer
- [RENUM](renum.md) - Renumber program lines and update line references
