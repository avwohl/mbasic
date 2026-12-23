# Python interpreter review against MBASIC 5.21

**22 December 2026** · [Python interpreter at e659d166][python] · [5.21 specification at 607067f][spec]

## Results after the fixes

**All 19 runnable examples in the specification now give the same output on the Python CLI and the 5.21 binary.**
The original test had one failure. The `CHAIN` example now prints `42 1`.
These examples cover only part of the language.

The comparison tables below show what the CLI did **before** the changes, at [e659d166][python].
The following table gives the current results for the cases in this review.

| Area | Result after the change |
| --- | --- |
| Program changes | A failed open leaves the program in memory. `RUN` cannot start the old program after a failed load. A file with header `FF` or `FE` gives error 54 before any edit. |
| Control flow | `RUN` and `CHAIN` transfer control. `LOAD` returns to the prompt. `LOAD "P",R` starts the new program. `MERGE "P"` supplies the default extension. |
| Line edits and files | `DELETE` checks the last line before the edit. A successful edit, `LOAD` or `CLEAR` invalidates `CONT`. Explicit `END` closes the files. |
| `COMMON` | `CHAIN` scans the old program for declarations. It keeps the requested scalars and arrays. `ALL` keeps all program variables. `CHAIN MERGE` also keeps default types and the array base. |
| File data | `GET` updates `EOF`. `INPUT$` reads from the current record. Sequential output preserves byte values. The host line ending remains the default. |
| Numbers and errors | `ERL` can hold line 65529. Integer literals with `%` round at entry. A value outside the range gives `Overflow` and leaves the old line intact. |
| User functions | Each result type can have its own definition. The interpreter checks the argument count and restores the caller’s variables after an error. |
| Language | The CLI accepts the names and expressions in the syntax table. It finds `DATA` after a colon in an `IF` branch. |
| Reports | `PRINT USING` checks types and evaluates each field in output order. The tests cover partial output, line width, `POS`, `TAB`, `SPC` and `LINE INPUT`. |
| CLI editor | A period selects the current line. `EDIT` accepts counts, `S` and `K`. `AUTO n,` uses the last increment. The CLI warns about lines longer than 255 characters. |

Two further tests on the binary clarified the `COMMON` rules.

- A plain `CHAIN` resets the base to zero. It keeps the element count in each dimension.
  If `A(1)` and `A(2)` hold 41 and 42 under `OPTION BASE 1`, the new program reads 41 and 42 at `A(0)` and `A(1)`.
  `CHAIN MERGE` keeps the original subscripts.
- If a scalar is absent or appears twice in `COMMON`, error 5 identifies the line of the invalid declaration.
  The scan finds a declaration at the start of a line or after a colon. It skips one directly after `THEN` or `ELSE`.

To use CRLF for sequential data files, enter `SET "cpm_line_endings" 1` before `OPEN`.
Use `SET "cpm_line_endings" 0` to restore the host default.
The option affects line breaks that `PRINT #` and `WRITE #` generate. `CHR$(10)` still writes one byte.

Run `python3 tests/regression/integration/test_mbasic_521_review.py` from the repository root to check the CLI cases.
The tests use temporary files and the expected results from the original binary.
The comparison with the specification applies to the Python CLI. Compiler and graphical interface behavior can differ.

**Remaining differences** include tokenized and protected program files, MBF exchange and CP/M disk extents.
Printer output and the unusual loop error below also remain open.
The interpreter retains IEEE arithmetic, host paths and the [existing extensions](#differences-to-keep).

## Original recommendations

| Priority | Change | Reason |
| --- | --- | --- |
| First | [Check program changes](#program-changes-and-execution) and [invalidate stale continuation positions](#continuation-and-file-lifetime) | A failed command can delete source or run the wrong code. |
| First | Repair [`CHAIN` and `COMMON`](#chain-and-common), `END` and [file reads and writes](#sequential-and-random-files) | Programs can lose values, read the wrong bytes or fail to detect the end of a file. |
| First | Preserve [`ERL`](#error-locations-above-32767), [function parameters](#user-functions) and [integer literals](#integer-literals) | Valid programs can take a different branch or lose the original error. |
| Next | Correct [names and syntax](#names-expressions-and-statements), `DATA`, [`PRINT USING`](#print-using) and cursor positions | Some valid programs fail. Others produce incorrect reports without an error. |
| Separate project | Support the exchange of [tokenized programs](#program-files) and [CP/M data files](#numeric-data) | File compatibility needs explicit format choices and tests with original files. |
| Keep | IEEE arithmetic, the host file system and the existing extensions | Existing programs and data files rely on these choices. |

If `RUN "file"` fails to open the file, stop before the current program runs.
If the last line in a `DELETE` range is absent, reject the command before any edit.
Also check the file format before [`LOAD` clears the current program](#program-files).

## Evidence and scope

I compared the [language specification][spec] with the Python interpreter and its command-line interface (CLI).
The local `com/mbasic.com` matched `mbasic2025/mbasic_521/com/mbasic.com` byte for byte (24,320 bytes).
I ran the CP/M binary with `cpmemu` and the checkout with Python 3.15.3 on macOS.
The host file system treated `P.BAS` and `P.bas` as the same name.
I used a separate temporary directory for each run.
For clarity, I omitted command echoes, prompts, load notices and some numeric padding from the results.

**Before the fixes, 18 of 19 program examples produced the same output.**
Only [`CHAIN` with an array and a scalar](#chain-and-common) failed.
The two other BASIC examples describe saved files. I compared the files separately.
These counts measure the examples only. They give no percentage for language compatibility.

I also checked individual rules with small programs. The [reference suite][suite] passed all 10 tests, including its checks of the 141 keyword entries.
The 40 numbered messages in [the error table][errors] match `src/error_codes.py` exactly.
Some statements still raise the wrong error.

The results apply to the CLI at the revision above. I did not run the other interfaces or the compilers.
The source notes identify where to start each fix. The [earlier issue list](MBASIC_521_DIVERGENCES_TODO.md) records prior work and design decisions.

## First fixes at the time of the review

### Program changes and execution

[Program management][commands] and [program transfer][transfer] define when control returns to the prompt.
Each row starts a new session. `P.BAS` is an ASCII file with one line, `100 PRINT 7`. `MISSING.BAS` is absent.

| Input | 5.21 | Python CLI |
| --- | --- | --- |
| Enter `10 PRINT 1`, then `RUN "MISSING"` | `File not found` | Same message, then prints `1` |
| Enter lines `10 PRINT 1` and `20 PRINT 2`, then `DELETE 10-15` | Error 5. Both lines remain. | Deletes line 10 |
| Same lines, then `DELETE 10-` | Error 5. Both lines remain. | Deletes both lines |
| Same lines, then `DELETE 15-20` | Deletes only line 20 | Same. The lower endpoint need not exist. |
| `LOAD "P",R` | Prints `7` | Loads the file and waits |
| `RUN "P",R` | Prints `7` | Prints `7`, then `Syntax error` |
| `MERGE "P"` | Merges `P.BAS` | `File not found`. `MERGE "P.BAS"` works. |
| Run the three lines below | Prints `10` and `7` | Also prints `30` from the old program |
| Replace line 20 with `20 LOAD "P"` | Prints `10` and returns to the prompt | Also prints `30` |

```basic
10 PRINT 10
20 RUN "P"
30 PRINT 30
```

A restart in memory has the same problem. With `20 RUN 40`, `30 PRINT 30:END` and `40 PRINT 40`, Python prints `10 40 30`.
The binary prints `10 40`.

A failed `LOAD` in a program can also bypass an error handler.

```basic
10 ON ERROR GOTO 100
20 LOAD "MISSING"
30 PRINT "CONT":END
100 PRINT ERR;ERL:END
```

The binary prints `53 20`. Python prints `File not found` and `CONT`.

In `src/interactive.py`, `cmd_load` prints some errors and returns the same value as a successful load.
In `src/interpreter.py`, `execute_run` can then call `cmd_run` on the old program.
Report the open failure to the caller. Preserve the separate 5.21 rules for an error after a file read starts.

End the old execution loop on a restart.
Honor `run_flag` from `parse_load` and parse `,R` in `parse_run`.
Use the same extension rule for `MERGE` as for `LOAD`.

For `DELETE`, check the upper endpoint before `delete_lines_from_program` removes any lines in `src/ui/ui_helpers.py`.
Keep the distinction between an omitted endpoint and an explicit line number.

### Continuation and file lifetime

After `10 PRINT 1`, `20 STOP` and `30 PRINT 3`, enter `RUN`.
Then try each case in a fresh session.

| Commands after the stop | 5.21 | Python CLI |
| --- | --- | --- |
| `CONT` | Prints `3` | Same |
| `CLEAR`, then `CONT` | `Can't continue` | Prints `3` |
| `DELETE 10`, then `CONT` | `Can't continue` | Prints `3` |
| `LOAD "P"`, then `CONT` | `Can't continue` | Prints `3` from the old program |
| Enter `15 X=2`, then `CONT` | `Can't continue` | Same |

Invalidate the saved position after a successful edit, replacement or `CLEAR`.
Use the same check as `InteractiveMode.cmd_cont` uses after a numbered edit.

For `10 OPEN "O",1,"F.DAT":END`, enter `RUN` and then `PRINT LOC(1)` at the prompt.
The binary reports `Bad file number`. Python prints `0`. With `STOP` both print `0`.
Both also print `0` when execution reaches the end of the last line without an explicit `END`.

Use the file cleanup from `execute_close` in `execute_end`. Keep these three cases separate.

### CHAIN and COMMON

The [file specification][chain] includes this example.

```basic
10 DIM A(5):A(1)=42:N=1
20 COMMON A(),N
30 CHAIN "PART2",100
```

For the test, `PART2.BAS` contained `100 PRINT A(1);N`.
The binary prints `42 1`. Python reports `Illegal function call in 100`.

Smaller tests isolate the failures. All target files below are ASCII.

| First program | Line 100 in `P.BAS` | 5.21 | Python CLI |
| --- | --- | --- | --- |
| `10 N=7:COMMON N:CHAIN "P"` | `PRINT N` | `7` | Error 5 in 100 |
| `10 N=7:CHAIN "P"` followed by `20 COMMON N` | `PRINT N` | `7` | `0` |
| `10 COMMON N:CHAIN "P"` | `PRINT N` | Error 5 in 10 | `0` |
| `10 DIM A(2):A(1)=7:COMMON A():CHAIN "P"` | `PRINT A(1)` | `7` | `0` |
| `10 DIM A(2):A(1)=7:CHAIN "P",,ALL` | `PRINT A(1)` | `7` | Error 5 in 100 |
| `10 N=7:CHAIN "P",,ALL` | `PRINT N` | `7` | `7` |
| `10 DEFINT A:CHAIN MERGE "P",100` | `A=1.5:PRINT A:B(0)=1:PRINT B(0)` | `2 1` | `1.5 1` |
| `10 DEFINT A:CHAIN "P",100` | Same | `1.5 1` | `2 1` |
| `10 OPTION BASE 1:CHAIN MERGE "P",100` | Same | `1.5`, then error 9 | `1.5 1` |

Scan the old program for `COMMON` even when execution skipped the declaration.
Keep the suffix and the array marker. `Parser.parse_common` discards `()`.
`InteractiveMode.cmd_chain` passes a dictionary of scalar values to `Runtime.update_variables`, which expects a list of variable descriptions.
`get_all_variables` omits array contents. The array branch of `update_variables` calls `_calculate_array_size`, which `Runtime` does not define.

Keep the array elements and dimension sizes. The [later tests](#results-after-the-fixes) explain how the base affects subscripts.
Reset default types on replacement and retain the types and base on a merge.
Check the same cases in `chain_into_program` for Tk and curses.

#### When does a file stay open?

On 5.21, the answer depends on the format of the target program.
I opened `TEST.DAT` on channel 1 for input. It contained one 128-byte record that started with `ABC`.
Both target programs contained `100 PRINT LOC(1);INPUT$(1,#1)`.

| Transfer | 5.21 with a tokenized target | 5.21 with an ASCII target |
| --- | --- | --- |
| `CHAIN "P"`, `RUN "P",R` or `LOAD "P",R` | `1 A` | `Bad file number in 100` |
| `RUN "P"` | `Bad file number in 100` | Same |

Python also lost the channel on the ASCII `CHAIN` test. `Runtime.reset_for_run` clears the file table.
Keep separate tests for the two formats. The general rule that files stay open needs this qualification.

### Sequential and random files

The [file rules][files] distinguish the logical record, the 128-byte disk record and the current CP/M extent.
The tests below use a fresh file for each case.

| Test | 5.21 | Python CLI | Proposed change |
| --- | --- | --- | --- |
| `OPEN "R",1,"F.DAT":GET 1,1:PRINT LOC(1);EOF(1)` on a new file | `1 -1` | `1 0` | Set the read status on `GET`. Clear it on a successful read. |
| One 128-byte record. `OPEN "R",1,"F.DAT":GET 1,2:PRINT EOF(1):GET 1,1:PRINT EOF(1)` | `-1` then `0` | `0` twice | Test both transitions so a loop can terminate. |
| One 128-byte record starts with `ABCDxx`. `OPEN "R",1,"F.DAT",4:GET 1,1:PRINT INPUT$(2,#1)` | `AB` | `xx` | Read from the record buffer at its cursor. |
| `OPEN "O",1,"F.DAT":PRINT #1,CHR$(233);:CLOSE 1`, then reopen for input and print `ASC(INPUT$(1,#1));EOF(1)` | `233 -1` | `195 0` | Preserve all byte values on a write and read. |
| Same test with `PRINT #1,"A"` and a line break. Read the second byte. | 13 (CR) | 10 (LF) | Offer CP/M line endings for byte-oriented programs. |

`execute_get` pads short reads and leaves the EOF flag unchanged.
`BuiltinFunctions.INPUT` reads the disk handle after `GET`, beyond the selected record.
Use the buffer that `_file_stream` already supplies to `INPUT #`.

Python writes text in the host encoding. The file contained `C3 A9` for byte `E9` on this host.
Sequential input reads bytes. Test `00`, `7F`, `80` and `FF` as well as `E9`, with a separate case for Ctrl+Z.

Record counts have a lower priority. `LOF` on a 129-sector input file gives 128 on the binary and 129 in Python.
After creation and immediate close, an empty sequential file gives 1 and 0 respectively.
After `INPUT$(128,1)` on a 128-byte file, `PRINT EOF(1);LOC(1)` gives `-1 2` and `-1 1`.

The binary checks the next sector. Python calculates `LOC` from the host position and saves the whole file size at open.
Implement the extent and buffer rules if CP/M disk compatibility is a goal.

### Error locations above 32767

The [line number range][lexical] extends to 65529. Error recovery fails in the upper half of that range.

```basic
10 ON ERROR GOTO 100:GOTO 40000
100 PRINT ERR;ERL:END
40000 ERROR 5
```

The binary prints `5 40000`. Python reports `Overflow in 40000` and skips the handler.
The same failure occurs with `PRINT SQR(-1)` and `PRINT 1/0` on line 40000.
For `ERROR 5`, both agree at 32767. Python fails at 32768 and 65529, even without a handler.

`src/interpreter.py` stores the line number in `erl%`. `src/parser.py` also treats `ERL` as a signed integer.
Store the full line number separately and return it as a numeric value.
Keep the signed 16-bit check when a program assigns `ERL` to an integer variable.

### User functions

[`DEF FN`][declarations] binds parameters for the duration of one call.
In Python, a local value can replace a global value after an error.

```basic
10 X=7:DEF FNA(X)=SQR(X):ON ERROR GOTO 100
20 PRINT FNA(-1)
30 PRINT X:END
100 PRINT X:RESUME NEXT
```

The binary prints `7` twice. Python prints `-1` twice.
`Interpreter._functioncall_value` restores the variables only after a successful evaluation.
Restore them on every exit, including an error while the interpreter assigns the parameters.

| Input | 5.21 | Python CLI |
| --- | --- | --- |
| `10 DEF FNA(X)=X+1:DEF FNA$(X$)=X$+"!":PRINT FNA(2);FNA$("A")` | `3 A!` | Error 18 |
| `10 DEF FNX(A,B)=A+B:PRINT FNX(2)` | Error 2 | `2` |
| `10 DEF FNX(A)=A+1:PRINT FNX(2,3)` | Error 2 | `3` |
| Direct command `DEF FNA(X)=X` | Error 12 | Accepts the definition. `PRINT FNA(3)` prints `3`. |

Use the name and result type as the key in `runtime.user_functions`.
Check the argument count and reject a direct definition.
Keep the current rule for a variable in the function body that changes type after the definition.
Both interpreters report `Type mismatch` for `DEF FNE(X)=X+Y:DEFSTR Y:Y="5":PRINT FNE(1)`.
That example in the earlier issue list now agrees.

### Integer literals

The [numeric conversion rules][numbers] apply to the literal itself, before arithmetic.

| Input | 5.21 | Python CLI |
| --- | --- | --- |
| `10 PRINT 1.9%*10` | `20` | `19` |
| `10 PRINT 1.5%;-1.5%;2.49%` | `2 -2 2` | `1.5 -1.5 2.49` |
| Enter `10 PRINT 1`, then `10 PRINT 40000%`, then `LIST` | `Overflow` at entry. The old line remains. | Stores the replacement |
| `10 PRINT -32768%` | `Overflow` at entry. The scanner reads the magnitude first. | Prints `-32768` |

`Lexer.read_number` retains the suffix but skips the range check for `%`.
Apply the integer conversion to decimal literals at entry. Reuse the existing refusal path for an out-of-range constant.
Keep the separate rules for unparsed `DATA` fields and signed hex and octal patterns.

## Next fixes at the time of the review

### Names, expressions and statements

The [keyword list][keywords], [lexical rules][lexical] and [grammar][grammar] specify when a word has a special meaning.
The following tests use one numbered line unless the example shows a second line.

| Input | 5.21 | Python CLI |
| --- | --- | --- |
| `AS=7:PRINT AS`, with separate tests for `ALL` and `BASE` | `7` | Error 2 |
| Same assignment and print for `OUTPUT`, `HELP`, `SET`, `SHOW`, `SETTINGS`, `SHOWSETTINGS`, `SETSETTING` and `LIMITS` | `7` | Error 2. `LIMITS` also prints a status report. |
| `REMARK=7:PRINT REMARK` | `7` | Treats the line as a comment |
| `TAB=7:PRINT TAB` or `SPC=7:PRINT SPC` | `7` | Error 2 |
| `PRINT TAB (3);"X"` | Prints the value of array element `TAB(3)`, initially 0, then `X` | Positions `X` in column 3 |
| A name of 41 letters followed by `=3:PRINT 1` | Error 2 | `1` |
| `DIM A[2]:A[1]=4:PRINT A[1]` | `4` | Error 2 |
| `IF 1,THEN PRINT 8` or `IF 1,GOTO 20` with `20 PRINT 9` | `8` or `9` | Error 2 |
| `PRINT 1=<2;2=>1` | `-1 -1` | Error 2 |
| `PRINT 2<=>1` and the five other orders of the three signs | `-1` for each | Error 2 |
| `PRINT 1+NOT 0` | `0` | Error 2 |
| `PRINT .` | `0` | Error 2 |
| `PRINT 1 2` | `12` | Two values, `1` and `2` |
| `PRINT 1E2#` | Prints `100`, then error 2 | Prints `100` without an error |
| `RETURN 10` with no active subroutine | Error 2 | Error 3 |

Start with the names that hide valid assignments. Recognize the extra commands only in their command contexts.
Require `(` immediately after `TAB` and `SPC` for a print item.
Check `KEYWORDS` in `src/tokens.py` and `read_identifier` in `src/lexer.py`.
Do not join digits across a line number, quoted text or a comment.

In `src/parser.py`, accept the optional comma in `parse_if` and the bracket form of subscripts.
Read a relation as a set of signs and reject duplicate signs.
Retain left-to-right comparisons and the current precedence of `NOT`.
The [standalone parser][parser] omits some forms by design. Use the binary for the runtime cases.

### DATA after a colon

```basic
10 IF 0 THEN X=1:DATA 7
20 READ A:PRINT A
```

The binary prints `7`. Python reports `Out of DATA in 20`.
The binary also finds the field when the condition is true.
With `10 IF 0 THEN DATA 7`, both report `Out of DATA`.
The colon matters.

`Runtime.setup` and `reset_for_run` collect top-level `DataStatementNode` objects.
Index `DATA` at the start of a line or after an unquoted statement separator, even within a conditional.
Keep the source line for `RESTORE` and `ERL`.
A scan that accepts every nested `DATA` would fail the second case.

### PRINT USING

The [format rules][formats] specify when to print literal text and evaluate a field.
The order affects the output, the cursor and the first error.

| Statement | 5.21 | Python CLI |
| --- | --- | --- |
| `PRINT USING "#";"A"` | Error 13 | `0` |
| `PRINT USING "!";7` | Error 13 | `7` |
| `PRINT USING 1;2` | Error 13 | Prints `1.0`, then error 5 |
| `PRINT USING "#";` | Error 22 | No error |
| `PRINT USING "#";1,,2` | Prints `1`, then error 2 | `12` |
| `PRINT USING "A#B#";1;SQR(-1)` | Prints `A1B`, then error 5 | Error 5 without the prefix |
| `PRINT USING "#";"1";SQR(-1)` | Error 13 at the first field | Error 5 at the second value |
| `PRINT USING "A#";POS(0)` | `A2` | `A1` |
| `WIDTH 5:PRINT USING "&";"ABCDEFG"` | `ABCDE` and `FG` on two lines | One line |
| `PRINT "PRE"; USING "##";1` | `PRE 1` | Error 2 |

`parse_print_using` skips extra separators. `execute_printusing` evaluates all values before output.
`UsingFormatter.format_values` converts values between strings and numbers.
Check the format type, then emit text and evaluate one value at a time.
Use the ordinary output column and width rules. Apply the same tests to `PRINT #`.

### Output and console input

| Test | 5.21 | Python CLI |
| --- | --- | --- |
| `PRINT "A";SPC(2):PRINT "B"` | `A  B` on one line | `B` on the next line |
| `PRINT "A";TAB(4):PRINT "B"` | `A  B` on one line | `B` on the next line |
| `LINE INPUT;"Q";A$:PRINT POS(0);A$` with response `A,B` | Column 5, then `A,B` | Column 1, then `A,B` |

Suppress the line break after a final `TAB` or `SPC`.
Preserve the first semicolon in `parse_line_input` and pass it to `execute_lineinput`.
Ordinary `INPUT;"Q";A` already gives column 7 after the response `123` in both interpreters.

## File exchange and optional features

### Program files

The [tokenized file example][tokens] starts with `10 PRINT "A"` and `20 GOTO 10`.
The test saved the program without a `RUN`.

| Operation | 5.21 | Python CLI |
| --- | --- | --- |
| `SAVE "TINY"` | First bytes `FF D4 61 0A 00 91` | Starts with `31 30 20 50`, the text `10 P` |
| `SAVE "P",A` after `10 ?1.00` | Lists `10 PRINT 1!` | Keeps `10 ?1.00` |
| `LOAD "P"` with a tokenized `P.BAS` from 5.21 | Loads the program | Error 5. A subsequent `LIST` shows no lines, even if a program was present before the load. |
| `MERGE "P.BAS"` with that binary file | Error 54 | Error 5 |
| `SAVE "LOCK",P` from the [protected mode example][protected] | Writes a file with header `FE` | Error 2 |

Check the header before `ProgramManager._load_from_stream` clears the program in `src/editing/manager.py`.
For an unsupported format, give a specific diagnostic and keep the old program. Reject either binary format on `MERGE` with error 54.

Keep text as the normal host format. For original files, add `FF` input first.
Use the [token table][keywords] and [record layout][tokens] to test an optional binary export.

Check `utils/detokenizer.py` before reuse. It assigns `LPRINT` to `9B` instead of `9E` and stops at line number zero.
The file terminator is a zero link. Line 0 is valid.
Leave protected programs to the original interpreter.

### Numeric data

Keep the existing IEEE arithmetic. Treat the byte format for data exchange as a separate choice.

| Expression | 5.21 | Python CLI |
| --- | --- | --- |
| `MKI$(-2)` | `FE FF` | `FE FF` |
| `MKS$(1.5)` | `00 00 40 81` | `00 00 C0 3F` |
| `MKD$(1.5)` | `00 00 00 00 00 00 40 81` | `00 00 00 00 00 00 F8 3F` |
| `SQR(2#)` | `1.41421` | `1.414213562373095` |
| `5^2=25` | `0` | `-1` |
| `1E-20*1E-20` | `0` | `9.99995E-41` |

The [5.21 numeric formats][numbers] use Microsoft Binary Format (MBF).
Python uses little-endian IEEE values in `MKS$`, `MKD$`, `CVS` and `CVD`.
A program can read its own output on both systems even when the bytes differ.
If original data files are important, add an explicit MBF option and test the bytes above in both directions.
Keep existing IEEE files readable. The record has no format tag.

The [function rules][functions] specify single precision for the math functions.
Python keeps double precision for several functions with double arguments and for powers with a double operand.
The [precision tests](https://github.com/avwohl/mbasic/blob/e659d166d2f19460b2d4c018ccae89742b98aada/tests/regression/interpreter/test_single_precision.py) document the choice for `SQR`.
The differences can affect equality tests and overflow. I would fix integer conversion first.

### Editor and printer

| Area | Evidence | Recommendation |
| --- | --- | --- |
| Current line | After lines 10 and 20, `LIST .` lists line 20 on 5.21. Python lists both and reports error 2. | Support the current line in ranges, `EDIT` and `AUTO`. |
| Line length | For `10 REM ` plus 249 letters, the console binary accepts 255 characters and rejects the last letter. Python keeps all 256. | Warn when a line cannot survive a save and reload. The Python file reader already checks 255. |
| Editing commands | Source review of `cmd_edit` and `cmd_auto` in `src/interactive.py` shows no count prefixes, `S` or `K` search, or previous increment for `AUTO n,`. | Add these if users need the original [editor commands][editor]. Keep the modern editing options. |
| Printer | `LPRINT "hello"` sends text to the printer on 5.21. Python reports error 5. Direct `LLIST` gives error 2 in Python. | Offer file output for printer reports if needed. Track `LPOS` and `WIDTH LPRINT` with that output. |
| Terminal timing | Source review shows that `execute_null` checks the count and emits no padding. | Keep this behavior on modern terminals. |

## Differences to keep

- Keep `OPEN "A"` and continuation after `MERGE` in a program. See the [project decision](MBASIC_521_DIVERGENCES_TODO.md#10-deliberate-and-staying-that-way).
  The binary reports `Bad file mode` for append and returns to the prompt after a successful merge.
- Keep host paths, source case, text listings and the option to use file numbers 1 through 15.
  The binary defaults to three user files. `OPEN "O",4,"F.DAT"` fails there unless the file limit permits it.
- Keep the [decision about memory](NO_MEMORY_MODEL.md). The interpreter estimates string space for `FRE`.
  `PEEK` supplies a random byte and `POKE` discards the value. `VARPTR` cannot supply a CP/M address.
- Keep the hardware limits. `INP` returns zero, `OUT` discards the byte and `WAIT` reports error 5 if the simulated input cannot satisfy the test.
  `DEF USR` checks the address. `USR` and `CALL` cannot execute machine code.

### Low priority for loop errors

I confirmed one result from [section 11 of the earlier review](MBASIC_521_DIVERGENCES_TODO.md) about the stack after an error.

```basic
10 ON ERROR GOTO 900
20 GOSUB 100
30 PRINT "BACK":END
100 FOR I%=32767 TO 32767
110 NEXT I%
120 RETURN
130 END
900 PRINT ERR;ERL:RESUME NEXT
```

Both report error 6 on line 110. The binary then reports error 3 on line 120. Python returns and prints `BACK`.
The separate stacks for `FOR` and `GOSUB` explain the difference.
I would defer a change to the stack for this unusual recovery path.

## Checks to retain

These cases agreed in both interpreters. They help detect regressions in the proposed fixes.

- `PRINT1` and `TOTAL` as variable names, `GO TO`, `GO SUB`, line 0 and line 65529.
- `PRINT "abc` without a final quote, quoted `DATA` with a colon, and `READ` across a `GOTO`.
- Left-to-right powers, the sign in `-2^2`, signed integer division and `MOD`, nested `IF`, `NEXT J,I` and `WHILE`.
- `RND;RND(0);RND(1)` after startup, a repeated first value after `CLEAR`, and the sequence after `RANDOMIZE 42`.
- `RESUME NEXT` on the same line, `ON ERROR GOTO 0` in a handler and `No RESUME` at the end of a handler.
- `PRINT USING` field reuse, fixed string widths, escaped literals, currency, a 24-position numeric field and rejection of 25 positions.
- `RENUM` updates an `IF` target and keeps the same digits in strings and `DATA`.
- `LOAD` stops at Ctrl+Z and reports `Direct statement in file` for an unnumbered statement.

## Reproduce a comparison

Use a new temporary directory for each interpreter when a test writes files.
Use the same input files in both directories.
For a statement in a table, add line number 10 if necessary. Then enter `RUN`.
For a direct command, omit the line number.

This example checks error recovery. Run it from the root of this repository with `cpmemu` on the command path.

```sh
mbasic_erl_example() {
    printf '%s\n' '10 ON ERROR GOTO 100:GOTO 40000' \
        '100 PRINT ERR;ERL:END' '40000 ERROR 5' RUN '' '' '' '' '' '' SYSTEM SYSTEM
}
mbasic_erl_example | cpmemu com/mbasic.com
mbasic_erl_example | python3 -S mbasic --ui cli
```

The blank lines let the CP/M interpreter poll the console during execution.
`-S` isolates the checkout from installed Python packages. Without it, Python on the test host imported `src.tokens` from another project.
The [binary test notes](https://github.com/avwohl/mbasic/blob/e659d166d2f19460b2d4c018ccae89742b98aada/tests/HOW_TO_RUN_REAL_MBASIC.md) describe the console setup.

[python]: https://github.com/avwohl/mbasic/tree/e659d166d2f19460b2d4c018ccae89742b98aada

[spec]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/index.md

[suite]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/parser/test_mbasic521.py

[lexical]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/lexical.md

[keywords]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/keywords.md

[grammar]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/grammar.md

[parser]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/parser.md

[errors]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/errors.md

[commands]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/statements.md#program-management

[declarations]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/statements.md#variables-and-declarations

[editor]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/statements.md#editor-commands

[functions]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/functions.md

[files]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/files.md

[transfer]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/files.md#program-transfer

[chain]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/files.md#chain-and-common

[formats]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/print-using.md

[tokens]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/tokens.md

[numbers]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/numbers.md

[protected]: https://github.com/avwohl/mbasic2025/blob/607067fc66de3d5aaf0b372bf01bb0347c4ad06e/docs/protected.md
