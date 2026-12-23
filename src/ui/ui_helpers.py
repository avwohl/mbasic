"""
UI Helper Functions - Portable logic for all UIs

This module contains UI-agnostic helper functions that can be used by
any UI (CLI, Tk, Web, Curses). No UI-framework dependencies (Tk, curses, web)
are allowed. Standard library modules (os, glob, re) and core interpreter
modules (runtime, parser, AST nodes) are permitted.

Functions for:
- Line renumbering with GOTO/GOSUB reference updates
- Smart line insertion with gap calculation
- Line number validation and utilities
- Error message formatting and display
- Position calculations and conversions
"""

from typing import Dict, List, Tuple, Optional, Set
import re

from src.renum import (
    RenumError, build_line_map, parse_renum_arguments, renumber_lines,
)


# Line Number Constants
MIN_LINE_NUMBER = 0
MAX_LINE_NUMBER = 65529
DEFAULT_START = 10
DEFAULT_INCREMENT = 10


def validate_line_number(line_num: int) -> bool:
    """Check if line number is in valid range.

    Args:
        line_num: Line number to validate

    Returns:
        True if valid (0-65529), False otherwise
    """
    return MIN_LINE_NUMBER <= line_num <= MAX_LINE_NUMBER


def parse_line_number(line_text: str) -> Optional[int]:
    """Extract line number from start of line text.

    Args:
        line_text: Line of BASIC code

    Returns:
        Line number or None if no number found

    Examples:
        >>> parse_line_number("10 PRINT")
        10
        >>> parse_line_number("  20 FOR I=1 TO 10")
        20
        >>> parse_line_number("REM comment")
        None
    """
    match = re.match(r'^\s*(\d+)', line_text)
    if match:
        return int(match.group(1))
    return None


def calculate_midpoint(line_before: int, line_after: int) -> Optional[int]:
    """Calculate line number between two lines.

    Args:
        line_before: Line number before insertion point
        line_after: Line number after insertion point

    Returns:
        Midpoint line number, or None if no room

    Examples:
        >>> calculate_midpoint(10, 20)
        15
        >>> calculate_midpoint(10, 11)
        None
        >>> calculate_midpoint(10, 30)
        20
    """
    if line_after - line_before <= 1:
        return None  # No room
    return (line_before + line_after) // 2


def find_insert_line_number(
    line_before: int,
    line_after: Optional[int],
    increment: int = DEFAULT_INCREMENT
) -> int:
    """Find appropriate line number for insertion.

    Args:
        line_before: Line number before insertion point
        line_after: Line number after insertion point (None if at end)
        increment: Preferred increment

    Returns:
        Suggested line number for new line

    Examples:
        >>> find_insert_line_number(10, 30, 10)
        20
        >>> find_insert_line_number(10, 11, 10)
        11  # Will trigger renumber suggestion
        >>> find_insert_line_number(30, None, 10)
        40
    """
    # If at end of program
    if line_after is None:
        return line_before + increment

    # Try midpoint first
    midpoint = calculate_midpoint(line_before, line_after)
    if midpoint is not None:
        return midpoint

    # No room - use line_before + 1 (caller should detect and renumber)
    return line_before + 1


def needs_renumber_for_insert(
    line_before: int,
    line_after: Optional[int],
    lines_to_insert: int = 1,
    increment: int = DEFAULT_INCREMENT
) -> bool:
    """Check if renumber needed to make room for insertion.

    Args:
        line_before: Line before insertion point
        line_after: Line after insertion point (None if at end)
        lines_to_insert: How many lines to insert
        increment: Desired increment between lines

    Returns:
        True if renumber needed, False if room available
    """
    if line_after is None:
        return False  # At end, always room

    available_space = line_after - line_before - 1
    needed_space = lines_to_insert * increment

    return available_space < needed_space


def build_line_mapping(
    old_lines: List[int],
    new_start: int,
    old_start: int,
    increment: int
) -> Dict[int, int]:
    """Build mapping from old to new line numbers for renumbering.

    Args:
        old_lines: Sorted list of current line numbers
        new_start: First new line number
        old_start: First old line number to renumber (earlier lines unchanged)
        increment: Increment between new line numbers

    Returns:
        Dictionary mapping old_line_num -> new_line_num

    Raises:
        RenumError: "Illegal function call" as in MBASIC (see src/renum.py)

    Examples:
        >>> build_line_mapping([10, 20, 30, 40], 100, 20, 10)
        {10: 10, 20: 100, 30: 110, 40: 120}
    """
    return build_line_map(old_lines, new_start, old_start, increment)


def renumber_program_lines(
    lines: Dict[int, str],
    new_start: int = DEFAULT_START,
    old_start: int = 0,
    increment: int = DEFAULT_INCREMENT
) -> Tuple[Dict[int, str], Dict[int, int]]:
    """Renumber program text and update the line number references.

    Only the digits of line numbers change.  All other text stays as it was.
    See src/renum.py for the rules (they follow MBASIC 5.21).

    Args:
        lines: Dictionary of line_number -> line_text (line number included)
        new_start: New starting line number (default 10)
        old_start: First line to renumber (lines before unchanged, default 0)
        increment: Increment between lines (default 10)

    Returns:
        Tuple of (new_lines_dict, line_mapping)

    Raises:
        RenumError: "Illegal function call" when the new numbers overlap
            lines that stay or go above 65529.

    Example:
        >>> lines = {10: "10 PRINT 'START'", 20: "20 GOTO 10"}
        >>> new_lines, mapping = renumber_program_lines(lines, 100, 0, 10)
        >>> new_lines[110]
        '110 GOTO 100'
    """
    new_lines, line_mapping, _messages = renumber_lines(
        lines, new_start, old_start, increment)
    return new_lines, line_mapping


def find_lines_needing_space(
    all_line_numbers: List[int],
    increment: int = DEFAULT_INCREMENT
) -> List[Tuple[int, int, int]]:
    """Find pairs of lines with insufficient space between them.

    Args:
        all_line_numbers: Sorted list of line numbers
        increment: Desired minimum increment

    Returns:
        List of (line_before, line_after, available_space) tuples
        where available_space < increment

    Example:
        >>> find_lines_needing_space([10, 11, 20, 30], increment=10)
        [(10, 11, 1)]
    """
    problems = []

    for i in range(len(all_line_numbers) - 1):
        line_before = all_line_numbers[i]
        line_after = all_line_numbers[i + 1]
        available = line_after - line_before - 1

        if available < increment:
            problems.append((line_before, line_after, available))

    return problems


def suggest_renumber_params(
    all_line_numbers: List[int],
    desired_increment: int = DEFAULT_INCREMENT
) -> Tuple[int, int, int]:
    """Suggest renumber parameters based on program size.

    Args:
        all_line_numbers: List of current line numbers
        desired_increment: Desired increment (default 10)

    Returns:
        Tuple of (new_start, old_start, increment)

    Examples:
        >>> suggest_renumber_params([10, 20, 30])
        (10, 0, 10)
        >>> suggest_renumber_params([5, 10, 15, 20] * 50)  # 200 lines
        (100, 0, 100)
    """
    line_count = len(all_line_numbers)

    # Choose increment based on program size
    if line_count < 50:
        increment = 10
    elif line_count < 200:
        increment = 20
    else:
        increment = 100

    # Use desired increment if specified
    if desired_increment and desired_increment > increment:
        increment = desired_increment

    # New start: keep it simple
    new_start = DEFAULT_START

    # Old start: renumber everything by default
    old_start = 0

    return new_start, old_start, increment


def parse_renum_args(args: str) -> Tuple[int, int, int]:
    """Parse RENUM command arguments like MBASIC 5.21.

    Args:
        args: Argument string, format: "new_start,old_start,increment"
              Parts can be left out (e.g. "100", "100,,20" or ",50,5")

    Returns:
        Tuple of (new_start, old_start, increment)

    Raises:
        RenumError: "Syntax error" for text that is not a line number or has
            extra parts, "Illegal function call" for an increment of 0

    Examples:
        >>> parse_renum_args("")
        (10, 0, 10)
        >>> parse_renum_args("100")
        (100, 0, 10)
        >>> parse_renum_args("100,50,20")
        (100, 50, 20)
        >>> parse_renum_args("100,,20")
        (100, 0, 20)
    """
    return parse_renum_arguments(args)


def parse_delete_args(args: str, all_line_numbers: List[int]) -> Tuple[int, int]:
    """Parse DELETE command arguments.

    Args:
        args: Argument string, format: "start-end", "start", "-end", or "start-"
        all_line_numbers: List of existing line numbers for defaults

    Returns:
        Tuple of (start_line, end_line)

    Syntax:
        DELETE 40       - Delete single line 40
        DELETE 40-100   - Delete lines 40 through 100 (inclusive)
        DELETE -40      - Delete all lines up to and including 40
        DELETE 40-      - Delete from line 40 to end of program

    Examples:
        >>> parse_delete_args("40", [10, 20, 30, 40, 50])
        (40, 40)
        >>> parse_delete_args("40-100", [10, 20, 30, 40, 50, 60])
        (40, 100)
        >>> parse_delete_args("-40", [10, 20, 30, 40, 50])
        (10, 40)
        >>> parse_delete_args("40-", [10, 20, 30, 40, 50])
        (40, 50)
    """
    if not args or not args.strip():
        raise ValueError("DELETE requires line number or range")

    args = args.strip()

    # Get min and max for defaults
    min_line = min(all_line_numbers) if all_line_numbers else 0
    max_line = max(all_line_numbers) if all_line_numbers else 0

    # Check if it's a range
    if '-' in args:
        parts = args.split('-', 1)

        # DELETE -40 (from start to 40)
        if not parts[0]:
            start = min_line
            end = int(parts[1].strip())
        # DELETE 40- (from 40 to end)
        elif not parts[1]:
            start = int(parts[0].strip())
            end = max_line
        # DELETE 40-100 (range)
        else:
            start = int(parts[0].strip())
            end = int(parts[1].strip())
    else:
        # DELETE 40 (single line)
        start = end = int(args)

    return start, end


def delete_line_range(
    lines: Dict[int, str],
    start: int,
    end: int
) -> Dict[int, str]:
    """Delete a range of lines from a program.

    Args:
        lines: Dictionary of line_number -> line_text
        start: First line number to delete (inclusive)
        end: Last line number to delete (inclusive)

    Returns:
        New dictionary with lines deleted

    Example:
        >>> lines = {10: "10 PRINT A", 20: "20 PRINT B", 30: "30 PRINT C"}
        >>> delete_line_range(lines, 10, 20)
        {30: "30 PRINT C"}
    """
    new_lines = {}
    for line_num, line_text in lines.items():
        if not (start <= line_num <= end):
            new_lines[line_num] = line_text
    return new_lines


def delete_lines_from_program(program_manager, args: str, runtime=None):
    """Delete lines from program using DELETE command syntax.

    This is the consolidated DELETE command implementation for all UIs.

    Args:
        program_manager: ProgramManager instance with .lines and .line_asts
        args: DELETE command arguments (e.g., "40", "40-100", "-40", "40-")
        runtime: Optional runtime object with statement_table to update

    Returns:
        List of deleted line numbers, or None if error

    Raises:
        ValueError: If arguments are invalid

    Examples:
        >>> deleted = delete_lines_from_program(pm, "40")  # Delete line 40
        >>> deleted = delete_lines_from_program(pm, "40-100")  # Delete range
        >>> deleted = delete_lines_from_program(pm, "-40")  # Delete from start
    """
    if not hasattr(program_manager, 'lines') or not program_manager.lines:
        raise ValueError("No program to delete from")

    # Parse arguments
    all_line_numbers = sorted(program_manager.lines.keys())
    start, end = parse_delete_args(args, all_line_numbers)
    if args.rstrip().endswith('-') or end not in program_manager.lines:
        raise ValueError("Illegal function call")

    # Find lines in range
    to_delete = [n for n in all_line_numbers if start <= n <= end]

    if not to_delete:
        raise ValueError(f"No lines in range {start}-{end}")

    # Delete from lines dict
    for line_num in to_delete:
        if line_num in program_manager.lines:
            del program_manager.lines[line_num]

        # Delete from line_asts if present
        if hasattr(program_manager, 'line_asts') and line_num in program_manager.line_asts:
            del program_manager.line_asts[line_num]

        # Update runtime if provided
        if runtime:
            if hasattr(runtime, 'statement_table'):
                runtime.statement_table.delete_line(line_num)

    return to_delete


def list_files(filespec: str = ""):
    """List files matching filespec (FILES command implementation).

    This is the consolidated FILES command implementation for all UIs.

    Args:
        filespec: File pattern to match (e.g., "*.BAS", "*.txt")
                  Empty string means "*" (all files)

    Returns:
        List of tuples: (filename, size_bytes, is_dir)
        size_bytes is None if file cannot be accessed

    Examples:
        >>> files = list_files("*.bas")
        >>> for name, size, is_dir in files:
        ...     print(f"{name} - {size} bytes")
    """
    import glob
    import os

    # Default pattern if no argument
    if not filespec:
        pattern = "*"
    else:
        # Remove quotes if present
        pattern = filespec.strip().strip('"').strip("'")

        # If pattern is empty after stripping, use default
        if not pattern:
            pattern = "*"

    # Get matching files
    files = sorted(glob.glob(pattern))

    # Build result list
    result = []
    for filename in files:
        try:
            if os.path.isdir(filename):
                result.append((filename, None, True))
            elif os.path.isfile(filename):
                size = os.path.getsize(filename)
                result.append((filename, size, False))
            else:
                result.append((filename, None, False))
        except OSError:
            result.append((filename, None, False))

    return result


def renum_program(program_manager, args: str, renum_callback=None,
                  runtime=None, messages=None):
    """Renumber program lines and update the line number references.

    This is the one RENUM implementation for all UIs.  It edits the text of
    each line: only the line number and the digits of line number references
    (GOTO, GOSUB, THEN, ELSE, ON ... GOTO/GOSUB, RESTORE, RESUME, RUN, ERL
    comparisons, LIST/DELETE/EDIT/AUTO ranges) change, as in MBASIC 5.21.
    Each changed line is parsed again to make its new AST.

    Args:
        program_manager: ProgramManager instance with .lines and .line_asts
        args: RENUM command arguments (e.g., "100", "100,0,10", "100,50")
        renum_callback: Not used.  Older callers passed a function that
                        changed AST nodes; the text is edited now.
        runtime: Optional runtime object to update with new line numbers
        messages: Optional list.  "Undefined line n in m" is appended for each
                  reference to a line that does not exist (the reference is
                  left as it is, like MBASIC does)

    Returns:
        Tuple of (old_lines, line_mapping) where:
            old_lines: List of original line numbers in order
            line_mapping: Dict mapping old line numbers to new line numbers

    Raises:
        RenumError (a ValueError): "Syntax error" or "Illegal function call".
            The program is not changed.

    Examples:
        >>> old, mapping = renum_program(pm, "100, 0, 10")
    """
    if not program_manager.lines:
        # MBASIC accepts RENUM with no program and does nothing
        return [], {}

    new_start, old_start, increment = parse_renum_args(args)
    old_lines = sorted(program_manager.lines.keys())
    new_lines, line_map, found = renumber_lines(
        program_manager.lines, new_start, old_start, increment)
    if messages is not None:
        messages.extend(found)

    # Build the new tables first, then assign: nothing changes on a failure.
    old_asts = program_manager.line_asts
    new_line_asts = {}
    for old_num in old_lines:
        new_num = line_map[old_num]
        text = new_lines[new_num]
        if text == program_manager.lines[old_num] and old_num in old_asts:
            new_line_asts[new_num] = old_asts[old_num]
            continue
        line_node, _error = program_manager.parse_single_line(
            text, new_num, defer_syntax_errors=True)
        if line_node is not None:
            new_line_asts[new_num] = line_node
        # A line that does not parse keeps its text and has no AST, as before.

    program_manager.line_asts = new_line_asts
    program_manager.lines = new_lines

    # Update runtime if provided
    if runtime and hasattr(runtime, 'statement_table'):
        from src.pc import PC
        runtime.statement_table.statements.clear()
        runtime.statement_table._keys_cache = None
        for line_node in new_line_asts.values():
            for stmt_offset, stmt in enumerate(line_node.statements):
                runtime.statement_table.add(PC(line_node.line_number, stmt_offset), stmt)

    return old_lines, line_map


# ============================================================================
# Error Formatting and Display
# ============================================================================

def format_error_message(
    message: str,
    line_number: Optional[int] = None,
    line_text: Optional[str] = None,
    column: Optional[int] = None,
    mbasic_style: bool = True
) -> str:
    """Format an error message with optional line context and position indicator.

    Args:
        message: Error message text
        line_number: BASIC line number where error occurred
        line_text: Full text of the line with error
        column: Column position of error (1-indexed, absolute position)
        mbasic_style: If True, prefix with "?" like MBASIC 5.21

    Returns:
        Formatted error message string

    Examples:
        >>> format_error_message("Division by zero", 100)
        '?Error in 100: Division by zero'

        >>> format_error_message("Syntax error", 20, "20 PRINT X Y", 12)
        '''?Syntax error in 20
        20 PRINT X Y
                   ^'''
    """
    parts = []

    # Build error line
    if mbasic_style:
        parts.append("?")

    if line_number is not None:
        parts.append(f"{message} in {line_number}")
    else:
        parts.append(message)

    result = ''.join(parts)

    # Add line context and position indicator if available
    if line_text and column is not None:
        result += f"\n{line_text}"
        # Add caret indicator at error position
        # Column is 1-indexed, so adjust for 0-indexed string
        if column > 0:
            result += f"\n{' ' * (column - 1)}^"

    return result


def format_syntax_error(
    line_number: int,
    line_text: str,
    column: Optional[int] = None,
    specific_message: Optional[str] = None
) -> str:
    """Format a syntax error with line context.

    Args:
        line_number: BASIC line number with error
        line_text: Full line text
        column: Optional column position of error
        specific_message: Optional specific error detail

    Returns:
        Formatted error message

    Example:
        >>> format_syntax_error(100, "100 PRINT X Y", 13, "Expected : or newline")
        '''?Syntax error in 100: Expected : or newline
        100 PRINT X Y
                    ^'''
    """
    if specific_message:
        message = f"Syntax error: {specific_message}"
    else:
        message = "Syntax error"

    return format_error_message(message, line_number, line_text, column)


def format_runtime_error(
    error_code: int,
    error_message: str,
    line_number: Optional[int] = None
) -> str:
    """Format a runtime error in MBASIC style.

    Args:
        error_code: Error code number (e.g., 11 for division by zero)
        error_message: Human-readable error description
        line_number: Line where error occurred

    Returns:
        Formatted error message

    Example:
        >>> format_runtime_error(11, "Division by zero", 250)
        '?11 Error in 250: Division by zero'
    """
    if line_number is not None:
        return f"?{error_code} Error in {line_number}: {error_message}"
    else:
        return f"?{error_code} Error: {error_message}"


def get_relative_column(line_text: str, absolute_column: int) -> int:
    """Convert absolute column position to relative (after line number).

    Args:
        line_text: Full line text with line number
        absolute_column: Absolute column position (1-indexed)

    Returns:
        Relative column position (spaces after line number)

    Example:
        >>> get_relative_column("10 PRINT X", 4)
        1
        >>> get_relative_column("100 PRINT X", 5)
        1
    """
    # Extract line number
    match = re.match(r'^(\d+)(\s+)', line_text)
    if match:
        line_num_len = len(match.group(1))
        spaces_len = len(match.group(2))
        # Relative position = absolute - line_num_len - 1
        # (subtract 1 because columns are 1-indexed)
        return absolute_column - line_num_len - 1
    else:
        # No line number, absolute = relative
        return absolute_column


def get_absolute_column(line_text: str, relative_column: int) -> int:
    """Convert relative column position to absolute.

    Args:
        line_text: Full line text with line number
        relative_column: Relative column position (spaces after line number)

    Returns:
        Absolute column position (1-indexed)

    Example:
        >>> get_absolute_column("10 PRINT X", 1)
        4
        >>> get_absolute_column("100 PRINT X", 1)
        5
    """
    # Extract line number
    match = re.match(r'^(\d+)(\s+)', line_text)
    if match:
        line_num_len = len(match.group(1))
        # Absolute = line_num_len + relative + 1
        # (add 1 because columns are 1-indexed)
        return line_num_len + relative_column + 1
    else:
        # No line number, relative = absolute
        return relative_column


def create_error_indicator(
    line_text: str,
    column: int,
    length: int = 1,
    indicator_char: str = '^'
) -> str:
    """Create a visual error indicator line.

    Args:
        line_text: The line with the error
        column: Column position of error (1-indexed)
        length: Number of characters to underline
        indicator_char: Character to use for indicator (default: ^)

    Returns:
        String with spaces and indicator characters

    Examples:
        >>> create_error_indicator("10 PRINT X", 10, 1)
        '         ^'
        >>> create_error_indicator("10 PRINT HELLO", 10, 5, '~')
        '         ~~~~~'
    """
    if column < 1:
        column = 1

    # Create indicator: spaces up to column, then indicator chars
    spaces = ' ' * (column - 1)
    indicators = indicator_char * max(1, length)

    return spaces + indicators


def format_parse_error_with_context(
    line_text: str,
    error_message: str,
    column: Optional[int] = None,
    token_length: Optional[int] = None
) -> str:
    """Format a parse error with line context and visual indicator.

    Args:
        line_text: The line being parsed
        error_message: Error description
        column: Column where error occurred
        token_length: Length of problematic token (for multi-char underline)

    Returns:
        Multi-line formatted error message

    Example:
        >>> format_parse_error_with_context(
        ...     "100 PRINT X Y",
        ...     "Expected : or newline",
        ...     13
        ... )
        '''Parse error: Expected : or newline
        100 PRINT X Y
                    ^'''
    """
    result = f"Parse error: {error_message}\n{line_text}"

    if column is not None:
        length = token_length if token_length else 1
        indicator = create_error_indicator(line_text, column, length)
        result += f"\n{indicator}"

    return result


def standardize_error_format(error_str: str) -> str:
    """Standardize error message format across different sources.

    Converts various error formats to consistent MBASIC-style format.

    Args:
        error_str: Raw error message

    Returns:
        Standardized error message

    Examples:
        >>> standardize_error_format("Syntax error")
        '?Syntax error'
        >>> standardize_error_format("Parse error at line 1, column 5: Expected :")
        '?Parse error: Expected :'
    """
    # Already in MBASIC format
    if error_str.startswith('?'):
        return error_str

    # Remove "Parse error at line X, column Y:" prefix
    error_str = re.sub(r'^Parse error at line \d+, column \d+:\s*', '', error_str)

    # Remove "Parse error:" prefix if present
    error_str = re.sub(r'^Parse error:\s*', '', error_str)

    # Add ? prefix for MBASIC style
    return f"?{error_str}"


def extract_error_location(error_str: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract line and column numbers from error message.

    Args:
        error_str: Error message that may contain position info

    Returns:
        Tuple of (line_number, column_number) or (None, None)

    Examples:
        >>> extract_error_location("Parse error at line 5, column 10: message")
        (5, 10)
        >>> extract_error_location("?Syntax error in 100")
        (100, None)
    """
    # Try "Parse error at line X, column Y" format
    match = re.search(r'line (\d+), column (\d+)', error_str)
    if match:
        return (int(match.group(1)), int(match.group(2)))

    # Try "in line X" or "in X" format (BASIC line number)
    match = re.search(r'in (?:line )?(\d+)', error_str)
    if match:
        return (int(match.group(1)), None)

    return (None, None)


# ============================================================================
# AST Serialization
# ============================================================================

def serialize_line(line_node):
    """Serialize a LineNode back to source text, preserving indentation.

    Args:
        line_node: LineNode AST to serialize

    Returns:
        str: Source text for the line

    Example:
        >>> from parser import Parser
        >>> from lexer import Lexer
        >>> line = "20   PRINT I"
        >>> lexer = Lexer(line)
        >>> tokens = lexer.tokenize()
        >>> parser = Parser(tokens, {}, source=line)
        >>> ast = parser.parse_line()
        >>> serialize_line(ast)
        '20   PRINT i'
    """
    # Start with line number
    line_num_str = str(line_node.line_number)
    parts = [line_num_str]

    # Preserve RELATIVE indentation (spaces after line number) from original source
    # This ensures indentation survives RENUM when line numbers change width
    if line_node.statements:
        # Try to calculate relative indentation from source_text if available
        relative_indent = 1  # Default: single space (fallback if source_text unavailable)

        if hasattr(line_node, 'source_text') and line_node.source_text:
            # Extract original line number and count spaces after it
            match = re.match(r'^(\d+)(\s+)', line_node.source_text)
            if match:
                # Spaces after line number in original
                relative_indent = len(match.group(2))
            # Note: If source_text doesn't match pattern (or is unavailable), falls back to relative_indent=1.
            # When does this occur?
            # 1. Programmatically inserted lines (no source_text attribute)
            # 2. Lines where source_text doesn't start with line_number + spaces (edge case)
            # Result: These lines get single-space indentation instead of preserving original spacing.
            # This is expected behavior - programmatically inserted lines use standard formatting.

        # Apply the relative indentation
        parts.append(' ' * relative_indent)

        # Serialize each statement
        for i, stmt in enumerate(line_node.statements):
            stmt_text = serialize_statement(stmt)
            if i == 0:
                parts.append(stmt_text)
            else:
                # Check if this is an inline comment (REM or apostrophe)
                # Comments should have spacing before them, not colon separator
                if type(stmt).__name__ == 'RemarkStatementNode':
                    # Inline comment - use standard spacing (4 spaces), no colon
                    parts.append('    ' + stmt_text)
                else:
                    parts.append(' : ' + stmt_text)

    return ''.join(parts)


def serialize_statement(stmt):
    """Serialize a statement node back to source text.

    Args:
        stmt: Statement AST node to serialize

    Returns:
        str: Source text for the statement

    Example:
        >>> # Assume we have a PrintStatementNode
        >>> serialize_statement(print_stmt)
        'PRINT "HELLO"'
    """
    stmt_type = type(stmt).__name__

    if stmt_type == 'PrintStatementNode':
        parts = ['PRINT']
        for i, expr in enumerate(stmt.expressions):
            if i > 0 and i <= len(stmt.separators):
                # Add separator from previous expression
                sep = stmt.separators[i-1] if i-1 < len(stmt.separators) else ''
                if sep:
                    parts.append(sep)
            parts.append(' ' if not parts[-1].endswith(' ') else '')
            parts.append(serialize_expression(expr))
        return ''.join(parts)

    elif stmt_type == 'GotoStatementNode':
        return f"GOTO {stmt.line_number}"

    elif stmt_type == 'GosubStatementNode':
        return f"GOSUB {stmt.line_number}"

    elif stmt_type == 'LetStatementNode':
        var_text = serialize_variable(stmt.variable)
        expr_text = serialize_expression(stmt.expression)
        return f"{var_text} = {expr_text}"

    elif stmt_type == 'EndStatementNode':
        return "END"

    elif stmt_type == 'ReturnStatementNode':
        return "RETURN"

    elif stmt_type == 'StopStatementNode':
        return "STOP"

    elif stmt_type == 'RemarkStatementNode':
        # Preserve comments using original syntax (REM or ')
        # Note: REMARK is converted to REM during parsing, not here
        if stmt.comment_type == "APOSTROPHE":
            return f"' {stmt.text}"
        else:  # REM, REMARK, or default
            return f"REM {stmt.text}"

    elif stmt_type == 'IfStatementNode':
        parts = ['IF ', serialize_expression(stmt.condition)]
        if stmt.then_line_number is not None:
            parts.append(f' THEN {stmt.then_line_number}')
        elif stmt.then_statements:
            parts.append(' THEN ')
            parts.append(' : '.join(serialize_statement(s) for s in stmt.then_statements))
        if stmt.else_line_number is not None:
            parts.append(f' ELSE {stmt.else_line_number}')
        elif stmt.else_statements:
            parts.append(' ELSE ')
            parts.append(' : '.join(serialize_statement(s) for s in stmt.else_statements))
        return ''.join(parts)

    elif stmt_type == 'ForStatementNode':
        var = serialize_variable(stmt.variable)
        start = serialize_expression(stmt.start_expr)
        end = serialize_expression(stmt.end_expr)
        parts = [f"FOR {var} = {start} TO {end}"]
        if stmt.step_expr:
            step = serialize_expression(stmt.step_expr)
            parts.append(f" STEP {step}")
        return ''.join(parts)

    elif stmt_type == 'NextStatementNode':
        if stmt.variables:
            vars_text = ', '.join(serialize_variable(v) for v in stmt.variables)
            return f"NEXT {vars_text}"
        return "NEXT"

    elif stmt_type == 'OnGotoStatementNode':
        expr = serialize_expression(stmt.expression)
        lines = ','.join(str(line) for line in stmt.line_numbers)
        return f"ON {expr} GOTO {lines}"

    elif stmt_type == 'OnGosubStatementNode':
        expr = serialize_expression(stmt.expression)
        lines = ','.join(str(line) for line in stmt.line_numbers)
        return f"ON {expr} GOSUB {lines}"

    elif stmt_type == 'OnErrorStatementNode':
        if stmt.line_number is not None:
            return f"ON ERROR GOTO {stmt.line_number}"
        else:
            return "ON ERROR GOTO 0"

    elif stmt_type == 'ErrorStatementNode':
        error_code = serialize_expression(stmt.error_code)
        return f"ERROR {error_code}"

    elif stmt_type == 'WhileStatementNode':
        cond = serialize_expression(stmt.condition)
        return f"WHILE {cond}"

    elif stmt_type == 'WendStatementNode':
        return "WEND"

    # For unhandled statement types, raise an error to prevent silent data corruption
    # Prevention strategy: Explicitly fail (with ValueError) rather than silently omitting
    # statements during RENUM, which would corrupt the program.
    # Note: There is no compile-time verification that all AST statement types are handled.
    # If new statement types are added to the parser, they won't be caught until runtime
    # when RENUM is attempted on code containing them. This is acceptable because the error
    # is explicit and prevents corruption (better than silently dropping statements).
    # ------------------------------------------------------------------
    # Statements below this line were unserializable until now, which meant
    # RENUM refused to run on any program containing one - INPUT, DIM, DEF FN,
    # OPEN and DATA between them cover almost every real BASIC program. 462 of
    # the 535 .bas files in this repo failed to round-trip.
    # ------------------------------------------------------------------

    elif stmt_type == 'InputStatementNode':
        parts = ['INPUT']
        if stmt.suppress_question and stmt.file_number is None:
            parts.append(';')  # INPUT; keeps the cursor on the line after the answer
        if stmt.file_number is not None:
            parts.append(f" #{serialize_expression(stmt.file_number)},")
        if stmt.prompt is not None:
            # The separator is the syntax: ';' keeps the "? ", ',' suppresses
            # it (prompt_comma), and getting this backwards changes what the
            # user sees.
            separator = ',' if stmt.prompt_comma else ';'
            parts.append(f" {serialize_expression(stmt.prompt)}{separator}")
        parts.append(' ' + ', '.join(serialize_variable(v) for v in stmt.variables))
        return ''.join(parts)

    elif stmt_type == 'LineInputStatementNode':
        parts = ['LINE INPUT;' if stmt.keep_cursor else 'LINE INPUT']
        if stmt.file_number is not None:
            parts.append(f" #{serialize_expression(stmt.file_number)},")
        if stmt.prompt is not None:
            parts.append(f" {serialize_expression(stmt.prompt)};")
        parts.append(' ' + serialize_variable(stmt.variable))
        return ''.join(parts)

    elif stmt_type == 'DimStatementNode':
        declarations = []
        for array in stmt.arrays:
            dimensions = ', '.join(serialize_expression(d) for d in array.dimensions)
            declarations.append(f"{array.name}({dimensions})")
        return 'DIM ' + ', '.join(declarations)

    elif stmt_type == 'ReadStatementNode':
        return 'READ ' + ', '.join(serialize_variable(v) for v in stmt.variables)

    elif stmt_type == 'DataStatementNode':
        return 'DATA ' + ', '.join(serialize_expression(v) for v in stmt.values)

    elif stmt_type == 'RestoreStatementNode':
        if getattr(stmt, 'line_number', None) is not None:
            return f"RESTORE {stmt.line_number}"
        return 'RESTORE'

    elif stmt_type == 'ClearStatementNode':
        parts = ['CLEAR']
        if stmt.string_space is not None:
            parts.append(f" {serialize_expression(stmt.string_space)}")
        memory_top = getattr(stmt, 'memory_top', None)
        if memory_top is not None or stmt.stack_space is not None:
            parts.append(' ' if stmt.string_space is None else '')
            parts.append(',')
            if memory_top is not None:
                parts.append(serialize_expression(memory_top))
            if stmt.stack_space is not None:
                parts.append(f",{serialize_expression(stmt.stack_space)}")
        return ''.join(parts)

    elif stmt_type == 'DefTypeStatementNode':
        # DEFINT I-K collapses back to ranges: the AST keeps the letters, and
        # writing them out one per line would be correct but unrecognisable.
        keyword = {
            'INTEGER': 'DEFINT', 'SINGLE': 'DEFSNG',
            'DOUBLE': 'DEFDBL', 'STRING': 'DEFSTR',
        }.get(getattr(stmt.var_type, 'name', str(stmt.var_type)), 'DEFINT')
        letters = sorted(letter.upper() for letter in stmt.letters)
        ranges = []
        start = previous = None
        for letter in letters:
            if start is None:
                start = previous = letter
            elif ord(letter) == ord(previous) + 1:
                previous = letter
            else:
                ranges.append((start, previous))
                start = previous = letter
        if start is not None:
            ranges.append((start, previous))
        spans = [first if first == last else f"{first}-{last}"
                 for first, last in ranges]
        return f"{keyword} {','.join(spans)}"

    elif stmt_type == 'DefFnStatementNode':
        parameters = ', '.join(serialize_variable(p) for p in stmt.parameters)
        body = serialize_expression(stmt.expression)
        if parameters:
            return f"DEF FN{stmt.name}({parameters}) = {body}"
        return f"DEF FN{stmt.name} = {body}"

    elif stmt_type == 'OpenStatementNode':
        mode = serialize_expression(stmt.mode_expr) if getattr(stmt, 'mode_expr', None) is not None else f'"{stmt.mode}"'
        parts = [f'OPEN {mode}, #{serialize_expression(stmt.file_number)}',
                 f", {serialize_expression(stmt.filename)}"]
        if stmt.record_length is not None:
            parts.append(f", {serialize_expression(stmt.record_length)}")
        return ''.join(parts)

    elif stmt_type == 'CloseStatementNode':
        if not stmt.file_numbers:
            return 'CLOSE'
        numbers = ', '.join(f"#{serialize_expression(n)}"
                            for n in stmt.file_numbers)
        return f"CLOSE {numbers}"

    elif stmt_type == 'ResetStatementNode':
        return 'RESET'

    elif stmt_type == 'FilesStatementNode':
        if getattr(stmt, 'filespec', None) is not None:
            return f"FILES {serialize_expression(stmt.filespec)}"
        return 'FILES'

    elif stmt_type == 'LprintStatementNode':
        parts = ['LPRINT']
        for i, expr in enumerate(stmt.expressions):
            if i > 0:
                separator = (stmt.separators[i - 1]
                             if i - 1 < len(stmt.separators) else '')
                parts.append(separator or ' ')
            parts.append(' ' if not parts[-1].endswith((' ', ';', ',')) else '')
            parts.append(serialize_expression(expr))
        return ''.join(parts)

    elif stmt_type == 'PrintUsingStatementNode':
        parts = ['PRINT']
        if stmt.file_number is not None:
            parts.append(f" #{serialize_expression(stmt.file_number)},")
        if stmt.prefix:
            parts.append(serialize_statement(stmt.prefix)[len('PRINT'):])
        parts.append(f" USING {serialize_expression(stmt.format_string)};")
        parts.append(' ' + '; '.join(serialize_expression(e)
                                     for e in stmt.expressions))
        if getattr(stmt, 'trailing_separator', False):
            # It suppresses the newline, so dropping it on the way back out
            # would put a line break into a report RENUM only meant to
            # renumber.
            parts.append(';')
        return ''.join(parts)

    elif stmt_type == 'NullStatementNode':
        return f"NULL {serialize_expression(stmt.count)}"

    elif stmt_type == 'WidthStatementNode':
        if getattr(stmt, 'lprint', False):
            return f"WIDTH LPRINT {serialize_expression(stmt.width)}"
        if getattr(stmt, 'bad_device', False):
            device = '' if stmt.device is None else f" {serialize_expression(stmt.device)}"
            return f"WIDTH {serialize_expression(stmt.width)},{device}"
        return f"WIDTH {serialize_expression(stmt.width)}"

    elif stmt_type == 'RandomizeStatementNode':
        if stmt.seed is not None:
            return f"RANDOMIZE {serialize_expression(stmt.seed)}"
        return 'RANDOMIZE'

    elif stmt_type == 'SwapStatementNode':
        return (f"SWAP {serialize_variable(stmt.var1)},"
                f" {serialize_variable(stmt.var2)}")

    elif stmt_type == 'EraseStatementNode':
        return 'ERASE ' + ', '.join(stmt.array_names)

    elif stmt_type == 'MidAssignmentStatementNode':
        target = serialize_expression(stmt.string_var)
        start = serialize_expression(stmt.start)
        value = serialize_expression(stmt.value)
        if stmt.length is not None:
            length = serialize_expression(stmt.length)
            return f"MID$({target}, {start}, {length}) = {value}"
        return f"MID$({target}, {start}) = {value}"

    elif stmt_type == 'PokeStatementNode':
        return (f"POKE {serialize_expression(stmt.address)},"
                f" {serialize_expression(stmt.value)}")

    elif stmt_type == 'OutStatementNode':
        return (f"OUT {serialize_expression(stmt.port)},"
                f" {serialize_expression(stmt.value)}")

    elif stmt_type == 'OptionBaseStatementNode':
        return f"OPTION BASE {stmt.base}"

    elif stmt_type == 'ResumeStatementNode':
        if stmt.line_number is None:
            return 'RESUME'
        if stmt.line_number == 0:
            return 'RESUME NEXT'
        return f"RESUME {stmt.line_number}"

    elif stmt_type == 'TronStatementNode':
        return 'TRON'

    elif stmt_type == 'TroffStatementNode':
        return 'TROFF'

    elif stmt_type == 'SystemStatementNode':
        return 'SYSTEM'

    elif stmt_type == 'SaveStatementNode':
        if getattr(stmt, 'ascii_flag', False):
            return f"SAVE {serialize_expression(stmt.filename)}, A"
        return f"SAVE {serialize_expression(stmt.filename)}"

    elif stmt_type == 'MergeStatementNode':
        return f"MERGE {serialize_expression(stmt.filename)}"

    elif stmt_type in ('LsetStatementNode', 'RsetStatementNode'):
        keyword = 'LSET' if stmt_type == 'LsetStatementNode' else 'RSET'
        return (f"{keyword} {serialize_variable(stmt.variable)}"
                f" = {serialize_expression(stmt.expression)}")

    elif stmt_type in ('GetStatementNode', 'PutStatementNode'):
        keyword = 'GET' if stmt_type == 'GetStatementNode' else 'PUT'
        parts = [f"{keyword} #{serialize_expression(stmt.file_number)}"]
        if getattr(stmt, 'record_number', None) is not None:
            parts.append(f", {serialize_expression(stmt.record_number)}")
        return ''.join(parts)

    elif stmt_type == 'WriteStatementNode':
        parts = ['WRITE']
        if getattr(stmt, 'file_number', None) is not None:
            parts.append(f" #{serialize_expression(stmt.file_number)}")
            if getattr(stmt, 'file_comma', True):
                parts.append(',')
        if getattr(stmt, 'sequence', None):
            parts.append(' ' + ''.join(x if isinstance(x, str) else serialize_expression(x)
                                       for x in stmt.sequence))
        elif stmt.expressions:
            parts.append(' ' + ', '.join(serialize_expression(e)
                                         for e in stmt.expressions))
        if getattr(stmt, 'trailing_separator', None):
            parts.append(stmt.trailing_separator)
        return ''.join(parts)

    elif stmt_type == 'CallStatementNode':
        target = serialize_expression(stmt.target)
        if getattr(stmt, 'arguments', None):
            arguments = ', '.join(serialize_expression(a) for a in stmt.arguments)
            return f"CALL {target}({arguments})"
        return f"CALL {target}"

    elif stmt_type == 'KillStatementNode':
        return f"KILL {serialize_expression(stmt.filename)}"

    elif stmt_type == 'NameStatementNode':
        return (f"NAME {serialize_expression(stmt.old_filename)}"
                f" AS {serialize_expression(stmt.new_filename)}")

    elif stmt_type == 'LoadStatementNode':
        if getattr(stmt, 'run_flag', False):
            return f"LOAD {serialize_expression(stmt.filename)}, R"
        return f"LOAD {serialize_expression(stmt.filename)}"

    elif stmt_type == 'DefUsrStatementNode':
        index = stmt.index if stmt.index else ''
        return f"DEF USR{index} = {serialize_expression(stmt.address)}"

    elif stmt_type == 'WaitStatementNode':
        parts = [f"WAIT {serialize_expression(stmt.port)},"
                 f" {serialize_expression(stmt.mask)}"]
        if getattr(stmt, 'select', None) is not None:
            parts.append(f", {serialize_expression(stmt.select)}")
        return ''.join(parts)

    elif stmt_type == 'CommonStatementNode':
        return 'COMMON ' + ', '.join(stmt.variables)

    elif stmt_type == 'NewStatementNode':
        return 'NEW'

    elif stmt_type == 'ContStatementNode':
        return 'CONT'

    elif stmt_type == 'FieldStatementNode':
        fields = ', '.join(
            f"{serialize_expression(width)} AS {serialize_variable(variable)}"
            for width, variable in stmt.fields)
        return f"FIELD #{serialize_expression(stmt.file_number)}, {fields}"

    elif stmt_type == 'RunStatementNode':
        if getattr(stmt, 'target', None) is not None:
            return f"RUN {serialize_expression(stmt.target)}"
        return 'RUN'

    elif stmt_type == 'ChainStatementNode':
        parts = ['CHAIN']
        if getattr(stmt, 'merge', False):
            parts.append(' MERGE')
        parts.append(f" {serialize_expression(stmt.filename)}")
        if getattr(stmt, 'start_line', None) is not None:
            parts.append(f", {serialize_expression(stmt.start_line)}")
        if getattr(stmt, 'all_flag', False):
            parts.append(', ALL')
        delete_range = getattr(stmt, 'delete_range', None)
        if delete_range:
            parts.append(f", DELETE {delete_range[0]}-{delete_range[1]}")
        return ''.join(parts)

    else:
        from src.debug_logger import debug_log
        error_msg = f"Unhandled statement type '{stmt_type}' in serialize_statement() - cannot serialize during RENUM"
        debug_log(f"ERROR: {error_msg}")
        raise ValueError(error_msg)



#: Binding power of each binary operator, loosest first. Used to decide when a
#: sub-expression has to be parenthesised on the way back out to source; the
#: order follows the parser's own precedence climb (parse_expression ->
#: parse_or -> parse_and -> parse_relational -> parse_additive ->
#: parse_modulo -> parse_integer_division -> parse_multiplicative ->
#: parse_power).
#:
#: MOD and \ each have a level of their own, as they do in MBASIC's operator
#: table - they are not at the same level as * and / . Leaving them there let
#: RENUM re-emit (12 \ 2) * 3 as "12 \ 2 * 3", which now reads back as
#: 12 \ (2 * 3) and is a different number.
_OPERATOR_PRECEDENCE = {
    'OR': 1, 'XOR': 1, 'EQV': 1, 'IMP': 1,
    'AND': 2,
    'EQUAL': 3, 'NOT_EQUAL': 3, 'LESS_THAN': 3, 'GREATER_THAN': 3,
    'LESS_EQUAL': 3, 'GREATER_EQUAL': 3,
    'PLUS': 4, 'MINUS': 4,
    'MOD': 5,
    # BACKSLASH, not INT_DIVIDE - the AST carries the TokenType, whose name is
    # BACKSLASH. The old key never matched, so \ fell to the default 0: it was
    # bracketed as a child whether it needed it or not, and never bracketed a
    # child of its own, which turned (A + B) \ C into A + B \ C.
    'BACKSLASH': 6,
    'MULTIPLY': 7, 'DIVIDE': 7,
    'POWER': 8,
}

#: Left-associative operators where a RIGHT operand of equal precedence still
#: needs brackets: a-(b-c) is not a-b-c, and a/(b/c) is not a/b/c. Addition and
#: multiplication are safe either way.
_BRACKET_EQUAL_RIGHT = {'MINUS', 'DIVIDE', 'BACKSLASH', 'MOD', 'POWER'}

#: '^' is left-associative, as in MBASIC 5.21: 2^3^2 is (2^3)^2 = 64. At equal
#: precedence it is the RIGHT operand that keeps its brackets: S^(T^U) is not
#: S^T^U (hence 'POWER' in the set above). One more case: a minus or NOT after
#: ^ takes the rest of the chain, so (2^-3)^2 must not be written 2^-3^2.


def _ends_in_sign(node):
    """True when the text of node ends in a minus or NOT that a following ^ would join."""
    kind = type(node).__name__
    if kind == 'UnaryOpNode':
        if _operator_name(node.operator) == 'PLUS':
            return _ends_in_sign(node.operand)
        return True
    if kind == 'BinaryOpNode':
        return _ends_in_sign(node.right)
    return False


def _operator_name(operator):
    """The TokenType name of an operator, however it is stored."""
    return getattr(operator, 'name', str(operator))


def _serialize_operand(operand, parent_operator, is_right):
    """Serialize one side of a binary operation, bracketing it if needed."""
    text = serialize_expression(operand)
    if type(operand).__name__ == 'UnaryOpNode':
        # (-X)^2 is not -X^2, and (NOT A)=B is not NOT A=B: a sign binds looser
        # than ^ and NOT binds looser than the relational operators. A sign
        # on the right of ^ needs no brackets (2^-1 is legal MBASIC).
        parent = _OPERATOR_PRECEDENCE.get(_operator_name(parent_operator), 0)
        if _operator_name(operand.operator) == 'NOT':
            return f"({text})" if parent >= 3 else text
        if not is_right and _operator_name(parent_operator) == 'POWER':
            return f"({text})"
        if (is_right and _operator_name(parent_operator) == 'POWER'
                and _operator_name(operand.operator) == 'PLUS'
                and type(operand.operand).__name__ == 'BinaryOpNode'):
            # A plus after ^ is ignored and the chain goes on left to right:
            # A^(+2^3) must keep its brackets or it re-reads as (A^2)^3.
            return f"({text})"
        return text
    if type(operand).__name__ != 'BinaryOpNode':
        return text

    parent = _OPERATOR_PRECEDENCE.get(_operator_name(parent_operator), 0)
    child = _OPERATOR_PRECEDENCE.get(_operator_name(operand.operator), 0)
    if child < parent:
        return f"({text})"
    if child == parent:
        name = _operator_name(parent_operator)
        if is_right and name in _BRACKET_EQUAL_RIGHT:
            return f"({text})"
        if not is_right and name == 'POWER' and _ends_in_sign(operand):
            return f"({text})"
    return text


def serialize_variable(var):
    """Serialize a variable reference.

    Args:
        var: VariableNode to serialize

    Returns:
        str: Variable reference text

    Example:
        >>> # Assume we have a VariableNode for "X$"
        >>> serialize_variable(var_node)
        'x$'
    """
    # Use original case if available, otherwise fall back to normalized name
    text = getattr(var, 'original_case', var.name) or var.name
    # Only add type suffix if it was explicit in the original source
    # Don't add suffixes that were inferred from DEF statements
    # Note: explicit_type_suffix is not always set (depends on parser implementation),
    # so getattr defaults to False if missing, preventing incorrect suffix output
    if var.type_suffix and getattr(var, 'explicit_type_suffix', False):
        text += var.type_suffix
    if var.subscripts:
        subs = ','.join(serialize_expression(sub) for sub in var.subscripts)
        text += f"({subs})"
    return text


def token_to_operator(token_type):
    """Convert a TokenType operator to its string representation.

    Args:
        token_type: TokenType enum value

    Returns:
        str: Operator string

    Example:
        >>> from src.tokens import TokenType
        >>> token_to_operator(TokenType.PLUS)
        '+'
    """
    # src.tokens, not tokens: the flat name only resolves when src/ happens to
    # be on sys.path, which is true when mbasic starts the UI and false for
    # anything importing src.* directly - so serializing an expression with an
    # operator raised ModuleNotFoundError. 75 of the 535 .bas files in this
    # repo failed to round-trip on it alone.
    from src.tokens import TokenType

    operator_map = {
        TokenType.PLUS: '+',
        TokenType.MINUS: '-',
        TokenType.MULTIPLY: '*',
        TokenType.DIVIDE: '/',
        TokenType.POWER: '^',
        TokenType.EQUAL: '=',
        TokenType.NOT_EQUAL: '<>',
        TokenType.LESS_THAN: '<',
        TokenType.ANY_RELATION: '<=>',
        TokenType.LESS_EQUAL: '<=',
        TokenType.GREATER_THAN: '>',
        TokenType.GREATER_EQUAL: '>=',
        TokenType.AND: 'AND',
        TokenType.OR: 'OR',
        TokenType.NOT: 'NOT',
        TokenType.MOD: 'MOD',
        TokenType.BACKSLASH: '\\',
    }

    return operator_map.get(token_type, str(token_type))


def serialize_expression(expr):
    """Serialize an expression node to source text.

    Args:
        expr: Expression AST node to serialize

    Returns:
        str: Expression source text

    Note:
        ERR and ERL are special system variables that are serialized without
        parentheses (e.g., "ERR" not "ERR()") when they appear as FunctionCallNode
        with no arguments, matching MBASIC 5.21 syntax.

    Example:
        >>> # Assume we have a NumberNode with value 100
        >>> serialize_expression(num_node)
        '100'
    """
    expr_type = type(expr).__name__

    if expr_type == 'NumberNode':
        # Preserve integer vs float representation
        # If the value is a whole number, show it without decimal point
        if isinstance(expr.value, float) and expr.value.is_integer():
            return str(int(expr.value))
        else:
            return str(expr.value)

    elif expr_type == 'StringNode':
        return f'"{expr.value}"'

    elif expr_type == 'VariableNode':
        return serialize_variable(expr)

    elif expr_type == 'BinaryOpNode':
        # Parentheses have to be put back where precedence would otherwise
        # change the meaning. The AST does not record them, so serializing
        # (12*Y0+M)/12 produced 12 * Y0 + M / 12 - different arithmetic, and
        # RENUM wrote it straight back into the user's program.
        op_str = token_to_operator(expr.operator)
        left = _serialize_operand(expr.left, expr.operator, is_right=False)
        right = _serialize_operand(expr.right, expr.operator, is_right=True)
        return f"{left} {op_str} {right}"

    elif expr_type == 'UnaryOpNode':
        operand = serialize_expression(expr.operand)
        op_str = token_to_operator(expr.operator) if hasattr(expr.operator, 'name') else str(expr.operator)
        if type(expr.operand).__name__ == 'BinaryOpNode':
            # -(A+B) is not -A+B. A sign binds looser than ^ only; NOT binds
            # looser than the relational operators.
            floor = 3 if op_str == 'NOT' else _OPERATOR_PRECEDENCE['POWER']
            if _OPERATOR_PRECEDENCE.get(_operator_name(expr.operand.operator), 0) < floor:
                operand = f"({operand})"
        if op_str == 'NOT':
            op_str = 'NOT '
        return f"{op_str}{operand}"

    elif expr_type == 'FunctionCallNode':
        # ERR and ERL are system variables (not functions) - serialize without ()
        # In BASIC: ERR returns error code, ERL returns error line (no parentheses)
        if expr.name in ('ERR', 'ERL') and len(expr.arguments) == 0:
            return expr.name
        args = ','.join(serialize_expression(arg) for arg in expr.arguments)
        return f"{expr.name}({args})"

    else:
        return "?"


def serialize_program(line_asts: Dict[int, 'LineNode']) -> Dict[int, str]:
    """Serialize all lines of a program from AST to text.

    Args:
        line_asts: Dictionary of line_number -> LineNode

    Returns:
        Dictionary of line_number -> line_text

    Example:
        >>> serialized = serialize_program(program.line_asts)
        >>> for line_num in sorted(serialized.keys()):
        ...     print(serialized[line_num])
    """
    result = {}
    for line_num in sorted(line_asts.keys()):
        line_node = line_asts[line_num]
        result[line_num] = serialize_line(line_node)
    return result


def chain_into_program(backend, program, filename, start_line, merge, all_flag,
                       delete_range, output, refresh):
    """CHAIN [MERGE] for the Tk and curses backends, which run a program by ticks.

    Loads (or merges) the file with the loader LOAD and MERGE use, then starts
    the new program with backend.cmd_run, as RUN "file" does.  Measured on
    MBASIC 5.21:
    - the file is opened first, so a missing file changes nothing (File not
      found, trappable by ON ERROR);
    - DELETE first-last removes the old lines before the merge, and is an
      Illegal function call, with nothing deleted, when the first or the last
      line is missing;
    - variables pass on with ALL; otherwise only the COMMON ones, also for MERGE;
    - a bad file line prints its bare message and stops the program (returns True);
    - a start line that the new program lacks prints Undefined line number.

    output(text) shows a line; refresh() redraws the editor.  Returns True when
    the running program must stop.
    """
    from src.error_codes import format_error_message, UNDEFINED_LINE_NUMBER

    import os
    filename = filename.strip().strip('"').strip("'")
    if '.' not in os.path.basename(filename):
        filename += '.bas'              # MBASIC supplies .BAS
    try:
        with open(filename, 'r') as stream:
            program.check_program_format(stream)
    except FileNotFoundError:
        # Raised rather than printed so that ON ERROR traps it and a running
        # program stops, as for LOAD and MERGE.
        raise RuntimeError(f"File not found: {filename}") from None

    first = last = None
    if delete_range and merge:
        first, last = (int(getattr(e, 'value', e)) for e in delete_range)
        if first not in program.lines or last not in program.lines:
            raise ValueError("Illegal function call")

    runtime = backend.runtime
    saved = runtime.chain_state(all_flag, merge, program.line_asts)
    if first is not None:
        program.delete_range(first, last)

    if merge:
        _success, errors, _added, _replaced = program.merge_from_file(filename)
    else:
        _success, errors = program.load_from_file(filename)
    for notice in program.take_notices():
        output(notice)
    if program.read_abort is not None:
        refresh()
        output(program.read_abort[1])
        return True
    for _line_num, error in errors:
        output(error)
    refresh()
    if start_line is not None and start_line not in program.line_asts:
        output(format_error_message(UNDEFINED_LINE_NUMBER))
        return True

    backend.cmd_run(start_line, chain_state=saved)
    return None
