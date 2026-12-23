---
title: MBASIC Compatibility Guide
type: reference
category: mbasic
keywords:
- compatibility
- differences
- limitations
- what works
- cpm
- mbasic 5.21
- portability
description: Compatibility of the Python interpreter with MBASIC 5.21 for CP/M
---

# MBASIC Compatibility Guide

## Our MBASIC vs Original 8080 MBASIC-80

This document describes compatibility between **MBASIC-2025** (this implementation) and the original MBASIC 5.21 for CP/M-80 (Intel 8080/Z80).

## Compatibility Level

The Python interpreter runs text listings from MBASIC 5.21.
The [interpreter review](../../dev/MBASIC_521_INTERPRETER_REVIEW.md) gives test programs and results from the original binary and the Python CLI.

### Program changes in the CLI

- `RUN "file"` starts the new program only if the load succeeds. A missing file gives error 53.
- `DELETE 10-20` requires line 20. Line 10 can be absent. `DELETE 10-` gives error 5.
- After a successful edit, `LOAD` or `CLEAR`, `CONT` cannot resume the old program.
- `CHAIN` keeps variables and arrays from `COMMON`. `CHAIN "file",,ALL` keeps all program variables.
- `CHAIN MERGE` keeps the default types and the array base. A plain `CHAIN` resets both.

## Supported Features

### Core Language

The interpreter supports these language features with the exceptions in the review.

- Variable types and type suffixes ($, %, !, #)
- Arithmetic, relational and logical operators
- Control flow (IF/THEN/ELSE, FOR/NEXT, WHILE/WEND, GOTO, GOSUB)
- Arrays and DIM statement
- DATA/READ/RESTORE
- DEF FN user-defined functions
- Error handling (ON ERROR, RESUME, ERR, ERL)

**Examples of built-in functions**

- Mathematical: SIN, COS, TAN, ATN, LOG, EXP, SQR, ABS, INT, SGN, etc.
- String: LEFT$, RIGHT$, MID$, LEN, CHR$, ASC, INSTR, etc.
- Type conversion: CINT, CSNG, CDBL, STR$, VAL
- System: INKEY$, FRE, POS

### File I/O

**Sequential files**

- OPEN "O", #1, "FILE.TXT"
- PRINT #1, data
- INPUT #1, variables
- LINE INPUT #1, string$
- CLOSE #1

The Python interpreter writes each `CHR$` value as one byte. By default, it uses the host convention for line breaks.
For CP/M line endings, enter `SET "cpm_line_endings" 1` before you open the output file.
Enter `SET "cpm_line_endings" 0` to restore the default.

**Line endings on input**

- CP/M MBASIC 5.21: Only recognizes CRLF (`\r\n`)
- This implementation: Recognizes CRLF, LF (`\n`), and CR (`\r`)
- CRLF treated as one line ending (not two)
- Empty lines preserved (e.g., `\n\n` = two lines)
- Cross-platform: Reads files from Linux, Windows, Mac

**CP/M end of file on sequential input**

- ^Z (Control-Z, ASCII 26) marks end of file
- Reading stops at first ^Z encountered
- Partial lines before ^Z are returned
- Data after ^Z is ignored
- Tested and verified against real MBASIC 5.21

See [Sequential Files Guide](../../user/sequential-files.md) for complete details.

**Random access files**

- OPEN "R", #1, "FILE.DAT", record_length
- FIELD #1, width AS field$, ...
- GET #1, record_number
- PUT #1, record_number
- LSET field$ = value$
- RSET field$ = value$

On a random file, `EOF` returns −1 after a short read. It returns 0 after a full record.
`GET` moves the cursor to the start of the record. `INPUT$` reads from that cursor.
The sector counts in `LOC` and `LOF` can differ from CP/M at a file or extent boundary.

**Binary I/O**

- MKI$/MKS$/MKD$ - Create binary representations
- CVI/CVS/CVD - Convert from binary
- LOC, LOF, EOF - File position queries

### Program Format

- Line numbers (0-65529)
- Multiple statements per line with `:`
- One logical line per input line in the CLI
- Comments with REM or `'`
- All line ending formats (CR, LF, CRLF)

The CLI saves text with `SAVE "NAME"` or `SAVE "NAME",A`.
To transfer a program from CP/M, use `SAVE "NAME",A` on the original interpreter.
For tokenized or protected files, the CLI reports `Bad file mode` and keeps the program in memory.
A text file with a bad line can still replace the program with the lines before the error.

## Intentional Differences

These features differ from CP/M MBASIC by design:

### 1. Hardware-Specific Features

**PEEK/POKE** - Emulated for compatibility

MBASIC 5.21:
```basic
10 POKE 1000, 42      ' Write to memory address 1000
20 X = PEEK(1000)     ' Read from memory address 1000
```

This implementation:
- POKE: Parsed and executes successfully, but performs no operation (no-op)
- PEEK: Returns random integer 0-255 (for RNG seeding compatibility)
- **PEEK does NOT return values written by POKE** - no memory state is maintained
- No access to actual system memory

**Why:** Programs often used `RANDOMIZE PEEK(0)` to seed random numbers. Since we cannot access real memory, PEEK returns random values to support this common pattern.

**Rationale:** Direct memory access is not portable across modern operating systems.

**INP, OUT and WAIT**

The interpreter checks the arguments. `INP` returns zero and `OUT` discards the value.
If the simulated input cannot satisfy `WAIT`, the interpreter reports `Illegal function call`.

**USR** - Not implemented

```basic
10 X = USR0(ARG)      ' Call machine code - NOT SUPPORTED
```

Error: "Illegal function call"

**Rationale:** Machine code calls are architecture-specific (Z80) and not portable.

### 2. File System Differences

**IMPORTANT:** File handling differs between UIs:

**CLI, Tk, and Curses UIs** - Real filesystem access:

MBASIC 5.21 (CP/M):
```basic
OPEN "O", #1, "B:FILE.TXT"    ' Drive letter
```

CLI/Tk/Curses UIs:
```basic
OPEN "O", #1, "FILE.TXT"           ' Current directory
OPEN "O", #1, "/path/to/file.txt"  ' Absolute path
OPEN "O", #1, "../data/file.txt"   ' Relative path
```

**File names:**
- CP/M: 8.3 format required (FILENAME.EXT)
- The Python interpreter supports host paths. The `cpm_file_names` option controls checks on simple file names in a program.

**Drive letters:**
- CP/M: A:, B:, C:, etc.
- CLI/Tk/Curses: OS-specific paths (/path, C:\path, etc.)

---

**Web UI** - In-memory virtual filesystem:

The Web UI uses a sandboxed in-memory filesystem for security:

```basic
OPEN "O", #1, "DATA.TXT"      ' Simple filename only
OPEN "O", #1, "GAME.BAS"      ' No paths allowed
```

**Storage and persistence:**
- Files stored in server-side memory (sandboxed filesystem per session)
- Files are lost on page refresh or when the session ends
- Settings (not files) persist in browser localStorage by default, or via Redis if configured - see [Web UI Settings](../ui/web/settings.md)
- Note: Session persistence means files survive multiple page operations within the same session, but a page refresh clears the session memory
- No persistent file storage across browser sessions
- 50 file limit, 1MB per file

**File naming:**
- Must be simple names (no slashes, no paths)
- Automatically uppercased by the virtual filesystem (CP/M style)
- 8.3 format recommended but not required
- Examples: DATA.TXT, PROGRAM.BAS, OUTPUT.DAT
- The uppercasing is a programmatic transformation for CP/M compatibility, not evidence of persistent storage

**Limitations:**
- No path support - simple filenames only
- No directories (paths like "folder/file.txt" not supported)
- Cannot save/load files to user's local disk (security restriction)

**Why different:**
- Security: No access to user's real filesystem
- Multi-user: Per-session isolation
- Portability: Works in any browser without filesystem API

### 3. Terminal Differences

**Screen control:**

MBASIC 5.21 was originally written for ASR33 teletypes and had no built-in terminal control codes.

This implementation:
- PRINT uses modern terminal or UI output
- No cursor positioning in program output (not in original MBASIC 5.21)
- No screen control commands available in BASIC programs

**Width statement**

`WIDTH` controls the line width for ordinary `PRINT` output. The initial width is 80.
`WIDTH LPRINT` checks the argument. The CLI has no printer output.

### 4. Memory Model

The original interpreter uses a shared address space for code, variables and strings.
Python tracks a byte budget for strings. `FRE` reports an estimate and `CLEAR` resets the program state.
See [the memory model decision](../../dev/NO_MEMORY_MODEL.md).

### 5. Numeric Precision

MBASIC 5.21 uses Microsoft Binary Format (MBF). The Python interpreter uses IEEE floating point.
Equality tests, overflow and the results of math functions can differ.
`MKI$` and `CVI` use the same signed 16-bit integers on both systems.
The bytes for `MKS$` and `MKD$` differ. `CVS` and `CVD` in Python expect IEEE data.

## Known Limitations

### Not Implemented

1. **Graphics statements** (not in MBASIC 5.21)
   - PSET, LINE, CIRCLE, etc. - These are from GW-BASIC, not MBASIC 5.21

2. **Sound statements** (not in MBASIC 5.21)
   - SOUND, PLAY, BEEP - These are from GW-BASIC, not MBASIC 5.21

3. **Machine language interface**
   - USR, CALL, VARPTR - Architecture-specific

4. **Hardware I/O**
   - INP, OUT, WAIT - Hardware-specific

## Testing Against Real MBASIC

You can verify behavior against authentic MBASIC 5.21 by running the original
interpreter (`com/mbasic.com`) under a CP/M emulator. **cpmemu** is the preferred
one - it maps host files directly, so no disk image is needed and the test files
can stay in `tests/`:

```bash
cd tests/
(cat test.bas && echo "RUN") | timeout 10 cpmemu ../com/mbasic.com
```

**tnylpo** is a supported alternate and takes the same command line:

```bash
cd tests/
(cat test.bas && echo "RUN") | timeout 10 tnylpo ../com/mbasic.com
```

See `tests/HOW_TO_RUN_REAL_MBASIC.md` for details, and
[Toolchain Policy](../../dev/TOOLCHAIN_POLICY.md) for why cpmemu is preferred.

## Porting Programs to This MBASIC

### From CP/M MBASIC 5.21

After you transfer a program, compare its output and files with the original results.
Check the [known differences](../../dev/MBASIC_521_INTERPRETER_REVIEW.md) for the statements that the program uses.

**Machine-specific features**

- PEEK/POKE - Remove or replace with variables
- INP/OUT - Remove hardware-specific code
- Drive letters - Update to OS paths
- Terminal control codes - Use UI features instead

### From GW-BASIC or BASICA

GW-BASIC added many features not in MBASIC 5.21:

**Not supported:**
- Graphics (PSET, LINE, CIRCLE, DRAW, etc.)
- Sound (SOUND, PLAY, BEEP)
- ON TIMER/ON KEY
- Many extended statements

**Workaround:** Stick to features common to both:
- Core language (IF/FOR/GOSUB/etc.)
- File I/O
- Math and string functions

### From QuickBASIC

QuickBASIC is significantly more advanced:

**Not supported:**
- Procedures (SUB/FUNCTION with DECLARE)
- Block IF/THEN/ELSEIF/END IF
- SELECT CASE
- DO/LOOP
- Many advanced features

**Workaround:** Translate to MBASIC 5.21 style:
- Use GOSUB instead of SUB
- Use IF/THEN/ELSE instead of SELECT CASE
- Use WHILE/WEND instead of DO/LOOP

## Modern Extensions

**MBASIC-2025** includes optional modern features that are **NOT in MBASIC 5.21**:

- **Debugging Commands**: BREAK, STEP, STACK (CLI only)
- **GUI Interfaces**: Curses, Tk, Web UIs
- **Visual Debugging**: Breakpoints, variable inspection, step visualization
- **Editor Features**: Syntax highlighting, find/replace, undo/redo
- **Enhanced File Handling**: Long filenames, paths, Unicode

See [Extensions Guide](extensions.md) for complete details.

**Important**: Using these extensions makes your program incompatible with original MBASIC 5.21.

## Error Messages

The 40 numbered messages in `src/error_codes.py` match the 5.21 error table.
`PRINT USING "#";"A"` gives `Type mismatch` on both interpreters.
`ERL` can report the full range of line numbers. Use a single or double variable to store values above 32767.
An assignment to an integer variable still gives `Overflow` for those values.

## Line Number Limits

Both MBASIC 5.21 and this implementation:
- **Valid range:** 0 to 65529
- **Line 65530+:** Not allowed
- **Renumbering:** RENUM command available

## String Limits

- **Maximum string length:** 255 characters (MBASIC 5.21 limit maintained)
- **String space** — A program can exhaust the string budget and receive error 14.

## Array Limits

- **Maximum dimensions:** Limited by available memory
- **Maximum subscript:** 32767 per dimension
- **OPTION BASE:** 0 or 1 (fully supported)

## File Limits

- **Maximum files open:** 15 (files #1 through #15)
- MBASIC 5.21 reserves file number 0 for program transfers. Use numbers 1 through 3 for the default CP/M configuration.
- For a random file, the Python interpreter accepts a record length from 0 through 128 bytes. The default is 128.

## See Also

- [Features](features.md) - Complete feature list
- [Getting Started](getting-started.md) - Installation and setup
- [Architecture](architecture.md) - Implementation details
- [Language Reference](../common/language/statements/index.md) - BASIC-80 language syntax
