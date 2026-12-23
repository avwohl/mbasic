"""
Parser for MBASIC 5.21

This is a two-pass recursive descent parser:
1. First pass: Collect all DEFINT/DEFSNG/DEFDBL/DEFSTR statements
2. Second pass: Parse the program with global type information

Key differences from interpreter:
- DEF type statements are applied globally at compile time
- Array dimensions must be constant expressions
- Variable types are fixed throughout the program

Expression parsing notes:
- Functions generally require parentheses: SIN(X), CHR$(65)
- Exception: Only RND and INKEY$ can be called without parentheses in MBASIC 5.21
  (this is specific to these two functions, not a general MBASIC feature)
"""

import re
from typing import Any, List, Optional, Dict, Set, Tuple
from src.tokens import Token, TokenType
from src.ast_nodes import *
from src.error_codes import error_code_for, MISSING_OPERAND
from src.keyword_case_manager import KeywordCaseManager
from src.debug_logger import debug_log


class ParseError(Exception):
    """Exception raised during parsing"""
    def __init__(self, message: str, token: Optional[Token] = None):
        self.message = message
        self.token = token
        if token:
            super().__init__(f"Parse error at line {token.line}, column {token.column}: {message}")
        else:
            super().__init__(f"Parse error: {message}")


# The number of arguments each built-in takes, as (fewest, most), by the name
# parse_builtin_function gives the call.  Measured on MBASIC 5.21: any other
# number is a Syntax error when the call runs.  INKEY$ is (1, 0) because it
# takes no brackets at all; INKEY$() and RND() are Syntax error too.
BUILTIN_ARITY = {
    **{name: (1, 1) for name in (
        'ABS', 'ATN', 'COS', 'SIN', 'TAN', 'EXP', 'LOG', 'SQR', 'INT', 'FIX',
        'SGN', 'ASC', 'VAL', 'LEN', 'PEEK', 'INP', 'USR', 'VARPTR', 'EOF',
        'FRE', 'LOC', 'LOF', 'POS', 'LPOS', 'TAB', 'SPC', 'CHR', 'STR',
        'SPACE', 'HEX', 'OCT', 'CINT', 'CSNG', 'CDBL', 'CVI', 'CVS', 'CVD',
        'MKI', 'MKS', 'MKD', 'RND')},
    'LEFT': (2, 2), 'RIGHT': (2, 2), 'STRING$': (2, 2),
    'MID': (2, 3), 'INSTR': (2, 3), 'INPUT$': (1, 2),
    'INKEY': (1, 0),
}

class Parser:
    """
    Recursive descent parser for MBASIC 5.21

    Two-pass compilation:
    1. collect_def_types() - Gather all DEFINT/DEFSNG/DEFDBL/DEFSTR statements
    2. parse_program() - Parse program with global type information
    """

    def __init__(self, tokens: List[Token], def_type_map: Dict[str, str] = None, source: str = "", keyword_case_manager: Optional[KeywordCaseManager] = None,
                 defer_syntax_errors: bool = False):
        self.tokens = tokens
        # MBASIC stores a line it cannot parse and fails only when the bad
        # statement runs.  With this flag a bad statement becomes a
        # SyntaxErrorStatementNode that holds the rest of the line.
        self.defer_syntax_errors = defer_syntax_errors
        self.position = 0
        self.source = source  # Original source code for statement highlighting
        self.source_lines = source.split('\n') if source else []  # Split into lines for easy access

        # Global type mapping from DEF statements
        # Maps first letter (a-z) to type (INTEGER, SINGLE, DOUBLE, STRING)
        if def_type_map is not None:
            # Use provided def_type_map (for interactive mode)
            self.def_type_map = def_type_map
        else:
            # Create new def_type_map (for batch mode)
            self.def_type_map: Dict[str, str] = {}
            # Default type is SINGLE for all letters (use lowercase since lexer normalizes to lowercase)
            for letter in 'abcdefghijklmnopqrstuvwxyz':
                self.def_type_map[letter] = TypeInfo.SINGLE

        # Symbol table - maps variable names to their types
        self.symbol_table: Dict[str, str] = {}

        # Keyword case manager - passed from lexer (already populated during tokenization)
        self.keyword_case_manager = keyword_case_manager or KeywordCaseManager(policy="force_lower")

        # Line number to position mapping for GOTO/GOSUB
        self.line_map: Dict[int, int] = {}

        # User-defined functions (DEF FN)
        self.functions: Dict[str, DefFnStatementNode] = {}

    # ========================================================================
    # Token Management
    # ========================================================================

    def current(self) -> Optional[Token]:
        """Get current token without advancing"""
        if self.position < len(self.tokens):
            return self.tokens[self.position]
        return None

    def peek(self, offset: int = 1) -> Optional[Token]:
        """Look ahead at token without advancing position.

        Args:
            offset: Number of positions to look ahead (default 1 = next token)
                    peek(1) returns next token, peek(2) returns token after that, etc.

        Returns:
            Token at position + offset, or None if past end
        """
        pos = self.position + offset
        if pos < len(self.tokens):
            return self.tokens[pos]
        return None

    def advance(self) -> Token:
        """Consume and return current token"""
        token = self.current()
        if self.at_end_of_tokens():
            raise ParseError("Unexpected end of tokens")
        self.position += 1
        return token

    def expect(self, token_type: TokenType) -> Token:
        """Consume token of expected type or raise error"""
        token = self.current()
        if self.at_end_of_tokens():
            raise ParseError(f"Expected {token_type.name}, got end of tokens")
        if token.type != token_type:
            raise ParseError(f"Expected {token_type.name}, got {token.type.name}", token)
        return self.advance()

    def match(self, *token_types: TokenType) -> bool:
        """Check if current token matches any of the given types"""
        if self.at_end_of_tokens():
            return False
        token = self.current()
        return token.type in token_types

    def at_end(self) -> bool:
        """Check if at end of tokens"""
        return self.position >= len(self.tokens) or self.current().type == TokenType.EOF

    def has_more_tokens(self) -> bool:
        """Check if there are more tokens to parse"""
        return self.current() is not None

    def at_end_of_tokens(self) -> bool:
        """Check if we've exhausted all tokens (alias for current() is None)"""
        return self.current() is None

    def at_end_of_line(self) -> bool:
        """Check if at end of logical line (NEWLINE or EOF)

        Use cases:
        - Line-level parsing in parse_program() where COLON separates statements on same line
        - Collecting DEF type statements across the program
        - Parsing function bodies in DEF FN where entire line is function definition

        Important: This does NOT check for COLON or comment tokens. For statement parsing,
        use at_end_of_statement() instead to properly stop at colons and comments.

        Note: Most statement parsing should use at_end_of_statement(), not this method.
        Using at_end_of_line() in statement parsing can cause bugs where comments are
        parsed as part of the statement instead of ending it.
        """
        if self.at_end_of_tokens():
            return True
        token = self.current()
        return token.type in (TokenType.NEWLINE, TokenType.EOF)

    def at_end_of_statement(self) -> bool:
        """Check if at end of current statement.

        A statement ends at:
        - End of line (NEWLINE or EOF)
        - Statement separator (COLON) - allows multiple statements per line
        - Comment (REM, REMARK, or APOSTROPHE) - everything after is ignored

        Use cases:
        - Parsing statement arguments (INPUT variables, NEXT variables, etc.)
        - Parsing expression lists in most statements
        - General statement boundary detection

        Special case: PRINT/LPRINT inside IF...THEN...ELSE need custom logic that
        also checks for ELSE token, since they can be nested in conditionals.

        Note: For PRINT/LPRINT, use at_end_of_statement() AND check for ELSE explicitly.
        """
        if self.at_end_of_tokens():
            return True
        token = self.current()
        return token.type in (TokenType.NEWLINE, TokenType.EOF, TokenType.COLON,
                              TokenType.REM, TokenType.REMARK, TokenType.APOSTROPHE)

    # ========================================================================
    # Two-Pass Compilation
    # ========================================================================

    def parse(self) -> ProgramNode:
        """
        Main entry point - performs two-pass compilation

        Returns:
            ProgramNode representing the parsed program
        """
        # Pass 1: Collect DEF type statements
        self.collect_def_types()

        # Reset position for second pass
        self.position = 0

        # Pass 2: Parse the program
        return self.parse_program()

    def collect_def_types(self):
        """
        First pass: Scan program for DEFINT/DEFSNG/DEFDBL/DEFSTR statements
        and build global type mapping.

        In compiled BASIC, these statements are applied globally to all
        variables, not executed sequentially like in interpreter.
        """
        while not self.at_end():
            token = self.current()

            # Skip to next line if we hit newline or EOF
            if token.type in (TokenType.NEWLINE, TokenType.EOF):
                self.advance()
                continue

            # Skip line numbers
            if token.type == TokenType.LINE_NUMBER:
                self.advance()
                continue

            # Check for DEF type statements
            if token.type in (TokenType.DEFINT, TokenType.DEFSNG, TokenType.DEFDBL, TokenType.DEFSTR):
                self.parse_def_type_declaration()
            else:
                # Skip to next statement or line
                self.skip_to_next_statement()

    def parse_def_type_declaration(self):
        """
        Parse DEFINT/DEFSNG/DEFDBL/DEFSTR statement and update type map

        Syntax: DEFINT A-Z or DEFINT A,B,C or DEFINT A-C,X-Z
        """
        def_token = self.advance()
        var_type = TypeInfo.from_def_statement(def_token.type)

        # Parse letter ranges
        while not self.at_end_of_line():
            # Skip COLON - it's a statement separator
            if self.match(TokenType.COLON):
                self.advance()
                break

            # Get first letter (already lowercase from lexer)
            token = self.current()
            if token.type != TokenType.IDENTIFIER:
                raise ParseError(f"Expected letter in DEF statement, got {token.type.name}", token)

            first_letter = token.value[0]
            self.advance()

            # Check for range (a-z)
            if self.match(TokenType.MINUS):
                self.advance()

                token = self.current()
                if token.type != TokenType.IDENTIFIER:
                    raise ParseError(f"Expected letter in DEF statement range, got {token.type.name}", token)

                last_letter = token.value[0]
                self.advance()

                # Apply type to range
                for letter in range(ord(first_letter), ord(last_letter) + 1):
                    self.def_type_map[chr(letter)] = var_type
            else:
                # Single letter
                self.def_type_map[first_letter] = var_type

            # Check for comma (more letters)
            if self.match(TokenType.COMMA):
                self.advance()

    def skip_to_next_statement(self):
        """Skip tokens until we reach a statement separator or newline"""
        while not self.at_end():
            token = self.current()
            if token.type in (TokenType.COLON, TokenType.NEWLINE, TokenType.EOF):
                if token.type == TokenType.COLON:
                    self.advance()
                return
            self.advance()

    # ========================================================================
    # Program Structure
    # ========================================================================

    def parse_program(self) -> ProgramNode:
        """
        Parse entire BASIC program

        A program is a sequence of numbered lines
        """
        lines: List[LineNode] = []

        # Build line number map first
        self.build_line_map()
        self.position = 0

        while not self.at_end():
            # Skip empty lines
            if self.match(TokenType.NEWLINE):
                self.advance()
                continue

            # Parse line
            line = self.parse_line()
            if line:
                lines.append(line)

        return ProgramNode(
            lines=lines,
            def_type_statements=self.def_type_map.copy()
        )

    def build_line_map(self):
        """
        Build mapping from line numbers to token positions
        for GOTO/GOSUB resolution
        """
        self.line_map.clear()
        pos = 0

        while pos < len(self.tokens):
            token = self.tokens[pos]

            # Look for line numbers at start of lines
            if token.type == TokenType.LINE_NUMBER:
                line_num = int(token.value)
                self.line_map[line_num] = pos

            pos += 1

    def _syntax_error_statement(self, to_end_of_line: bool = False) -> StatementNode:
        """Take the tokens of one bad statement as a statement that fails when it runs.

        The statement ends at the next ':' (or ELSE), as MBASIC finds the end
        of a statement when it skips one: RESUME NEXT after the error goes on
        with the statement behind the ':'.  With to_end_of_line the statement
        takes the rest of the line, ':' and ELSE included (see
        _parse_statement_or_defer).
        """
        token = self.current()
        self.position += 1
        while not self.at_end_of_line() and (
                to_end_of_line or not self.match(TokenType.COLON, TokenType.ELSE)):
            self.position += 1
        text = ""
        if token is not None and token.line >= 1 and token.line <= len(self.source_lines):
            end = self.current()
            line_text = self.source_lines[token.line - 1]
            stop = end.column - 1 if end is not None and end.line == token.line and \
                end.type in (TokenType.COLON, TokenType.ELSE) else len(line_text)
            text = line_text[max(token.column - 1, 0):stop].rstrip('\r\n ')
        return SyntaxErrorStatementNode(
            text=text,
            line_num=token.line if token else 0,
            column=token.column if token else 0)

    def _parse_statement_or_defer(self) -> Optional[StatementNode]:
        """parse_statement, but with defer_syntax_errors a bad statement is kept as a run-time error."""
        if not self.defer_syntax_errors:
            return self.parse_statement()
        start = self.position
        try:
            stmt = self.parse_statement()
            if self.match(TokenType.ILLEGAL):
                stmt = self._statement_with_stray_text(start, stmt)
            return stmt
        except Exception as e:
            debug_log(f"statement kept as a run-time Syntax error: {e}", level=1)
            self.position = start
            if self.tokens[start].type == TokenType.ELSE:
                # A second ELSE, or one behind a ':' outside an IF: MBASIC runs
                # the ELSE token as "skip the rest of the line", no error.
                bad = self._syntax_error_statement(to_end_of_line=True)
                bad.stray_else = True
                return bad
            kept = self._print_before_stray_text(start)
            if kept is not None:
                return kept
            # When the operand that ran out is met as ELSE (A=ELSE  A=1+ELSE) the
            # binary has read the ELSE already, and RESUME NEXT goes on at the
            # next line: what follows on the line is skipped. Measured with
            # A=ELSE:PRINT "x", with IF..THEN A=ELSE ELSE.., and after ELSE.
            missing = error_code_for(e) == MISSING_OPERAND
            at_else = missing and re.search(r'expression: else\b', str(e).lower()) is not None
            bad = self._syntax_error_statement(to_end_of_line=at_else)
            bad.partial_calls = list(reversed(getattr(e, 'partial_calls', [])))
            if missing:
                bad.error_code = MISSING_OPERAND    # A=  PRINT 1+  DEF USR=
            return bad

    def _print_before_stray_text(self, start: int) -> Optional[StatementNode]:
        """PRINT "a";$ prints a and then fails: keep the PRINT up to the stray text.

        Returns the PRINT or LPRINT statement parsed up to the first ILLEGAL
        token (the position is left at that token), or None.
        """
        if self.tokens[start].type not in (TokenType.PRINT, TokenType.LPRINT):
            return None
        stop = start
        while stop < len(self.tokens) and self.tokens[stop].type not in (
                TokenType.ILLEGAL, TokenType.COLON, TokenType.NEWLINE, TokenType.EOF):
            stop += 1
        if stop >= len(self.tokens) or self.tokens[stop].type != TokenType.ILLEGAL:
            return None
        illegal = self.tokens[stop]
        self.tokens[stop] = Token(TokenType.COLON, ':', illegal.line, illegal.column)
        try:
            self.position = start
            stmt = self.parse_statement()
            ok = self.position == stop
        except Exception:
            ok = False
        finally:
            self.tokens[stop] = illegal
        if not ok:
            self.position = start
            return None
        return stmt

    # Statements that look at the end of the statement before they do anything:
    # with stray text behind the keyword ("END%", "WEND%=1") the binary gives the
    # Syntax error and does not run the statement.
    _CHECK_END_FIRST = (TokenType.END, TokenType.WEND, TokenType.RETURN, TokenType.NEXT,
                        TokenType.STOP, TokenType.SYSTEM, TokenType.NEW)

    def _statement_with_stray_text(self, start: int, stmt: StatementNode) -> StatementNode:
        """A statement parsed but stray text follows it ("RESUME$", "PRINT 1;$").

        The stray text belongs to the statement in the binary.  Most statements
        run and meet the stray text last (PRINT prints first); the ones in
        _CHECK_END_FIRST fail before they run; RESUME never looks at the rest;
        RESTORE reads the stray text as a line number that does not exist (error 8).
        """
        kind = self.tokens[start].type
        if kind in self._CHECK_END_FIRST:
            self.position = start
            return self._syntax_error_statement()
        if kind == TokenType.RESTORE:
            self.position = start
            bad = self._syntax_error_statement()
            bad.error_code = 8
            return bad
        if kind == TokenType.RESUME:
            while not self.at_end_of_line() and not self.match(TokenType.COLON, TokenType.ELSE):
                self.position += 1
        return stmt

    def parse_line(self) -> Optional[LineNode]:
        """
        Parse a single line

        Syntax: line_number statement [: statement]* NEWLINE
        """
        # Expect line number
        if not self.match(TokenType.LINE_NUMBER):
            # Skip to next line if no line number
            self.skip_to_next_line()
            return None

        line_num_token = self.advance()
        line_number = int(line_num_token.value)

        # Parse statements on this line
        # Note: We don't store source_text itself - AST is the source of truth
        # (but we do track char positions for highlighting)
        statements: List[StatementNode] = []

        while not self.at_end_of_line():
            # Handle empty statements (multiple colons or colon at start of line)
            if self.match(TokenType.COLON):
                self.advance()
                continue

            # Track statement start position (column of first token)
            stmt_start_token = self.current()
            stmt_start_col = stmt_start_token.column if stmt_start_token else 0

            stmt = self._parse_statement_or_defer()

            if stmt:
                # Track statement end position (column after last token consumed)
                # Use the position before we advance to the colon/newline
                prev_pos = self.position - 1
                if prev_pos >= 0 and prev_pos < len(self.tokens):
                    last_token = self.tokens[prev_pos]
                    # Estimate end position as start + length of token value
                    if hasattr(last_token, 'value') and last_token.value:
                        stmt_end_col = last_token.column + len(str(last_token.value))
                    else:
                        stmt_end_col = last_token.column + 1
                else:
                    stmt_end_col = stmt_start_col + 1

                # Set character positions on statement for highlighting
                # Convert from 1-based column to 0-based array index
                stmt.char_start = stmt_start_col - 1 if stmt_start_col > 0 else 0
                stmt.char_end = stmt_end_col - 1 if stmt_end_col > 0 else 0

                statements.append(stmt)

            # Check for statement separator
            if self.match(TokenType.COLON):
                self.advance()
            elif self.match(TokenType.SEMICOLON):
                # Allow trailing semicolon at end of line only (treat as no-op).
                # Context matters: Semicolons have different meanings in different contexts:
                # - WITHIN PRINT/LPRINT: item separators (parsed there, not at statement level)
                # - BETWEEN statements: MBASIC primarily uses COLON (:) to separate statements
                # - Trailing semicolon: Allowed only at end-of-line or before colon (acts as no-op)
                self.advance()
                # If there's more content after the semicolon (not end-of-line, not colon), it's an error.
                if not self.at_end_of_line() and not self.match(TokenType.COLON):
                    token = self.current()
                    if self.defer_syntax_errors:
                        statements.append(self._syntax_error_statement())
                        continue
                    raise ParseError(f"Expected : or newline after ;, got {token.type.name}", token)
            elif self.match(TokenType.REM, TokenType.REMARK, TokenType.APOSTROPHE):
                # Allow REM/REMARK/' without colon after statement (standard MBASIC)
                # These consume rest of line as a comment
                stmt = self.parse_remark()
                if stmt:
                    statements.append(stmt)
                break  # Comment ends the line
            elif not self.at_end_of_line():
                # Expected COLON or NEWLINE
                token = self.current()
                if self.defer_syntax_errors:
                    stray_else = token.type == TokenType.ELSE
                    bad = self._syntax_error_statement(to_end_of_line=stray_else)
                    bad.stray_else = stray_else     # see _parse_statement_or_defer
                    statements.append(bad)
                    continue
                raise ParseError(f"Expected : or newline, got {token.type.name}", token)

        # Consume NEWLINE
        if self.match(TokenType.NEWLINE):
            self.advance()

        return LineNode(
            line_number=line_number,
            statements=statements,
            line_num=line_num_token.line,
            column=line_num_token.column
        )

    def skip_to_next_line(self):
        """Skip tokens until next NEWLINE"""
        while not self.at_end():
            if self.match(TokenType.NEWLINE):
                self.advance()
                return
            self.advance()

    # ========================================================================
    # Statement Parsing
    # ========================================================================

    def parse_statement(self) -> Optional[StatementNode]:
        """
        Parse a single statement

        Dispatches to specific statement parsers based on keyword
        """
        if self.at_end_of_tokens():
            return None
        token = self.current()

        # Comments
        if token.type in (TokenType.REM, TokenType.REMARK, TokenType.APOSTROPHE):
            return self.parse_remark()

        # I/O statements
        elif token.type in (TokenType.PRINT, TokenType.QUESTION):
            return self.parse_print()
        elif token.type == TokenType.LPRINT:
            return self.parse_lprint()
        elif token.type == TokenType.INPUT:
            return self.parse_input()
        elif token.type == TokenType.LINE_INPUT:
            return self.parse_line_input()
        elif token.type == TokenType.WRITE:
            return self.parse_write()
        elif token.type == TokenType.READ:
            return self.parse_read()
        elif token.type == TokenType.DATA:
            return self.parse_data()
        elif token.type == TokenType.RESTORE:
            return self.parse_restore()

        # Control flow
        elif token.type == TokenType.IF:
            self._if_depth = getattr(self, '_if_depth', 0) + 1
            outer_in_else = getattr(self, '_in_else', False)
            self._in_else = False       # an IF in an ELSE starts with its THEN clause
            try:
                return self.parse_if()
            finally:
                self._if_depth -= 1
                self._in_else = outer_in_else
        elif token.type == TokenType.FOR:
            return self.parse_for()
        elif token.type == TokenType.NEXT:
            return self.parse_next()
        elif token.type == TokenType.WHILE:
            return self.parse_while()
        elif token.type == TokenType.WEND:
            return self.parse_wend()
        elif token.type == TokenType.GOTO:
            return self.parse_goto()
        elif token.type == TokenType.GOSUB:
            return self.parse_gosub()
        elif token.type == TokenType.RETURN:
            return self.parse_return()
        elif token.type == TokenType.ON:
            return self.parse_on()
        elif token.type == TokenType.CHAIN:
            return self.parse_chain()

        # Variable declarations
        elif token.type == TokenType.DIM:
            return self.parse_dim()
        elif token.type == TokenType.ERASE:
            return self.parse_erase()
        elif token.type in (TokenType.DEFINT, TokenType.DEFSNG, TokenType.DEFDBL, TokenType.DEFSTR):
            return self.parse_deftype()
        elif token.type == TokenType.DEF:
            return self.parse_deffn()
        elif token.type == TokenType.COMMON:
            return self.parse_common()

        # File I/O
        elif token.type == TokenType.OPEN:
            return self.parse_open()
        elif token.type == TokenType.CLOSE:
            return self.parse_close()
        elif token.type == TokenType.RESET:
            return self.parse_reset()
        elif token.type == TokenType.KILL:
            return self.parse_kill()
        elif token.type == TokenType.NAME:
            return self.parse_name()
        elif token.type == TokenType.LSET:
            return self.parse_lset()
        elif token.type == TokenType.RSET:
            return self.parse_rset()
        elif token.type == TokenType.FIELD:
            return self.parse_field()
        elif token.type == TokenType.GET:
            return self.parse_get()
        elif token.type == TokenType.PUT:
            return self.parse_put()

        # Other statements
        elif token.type == TokenType.LET:
            return self.parse_let()
        elif token.type == TokenType.END:
            return self.parse_end()
        elif token.type == TokenType.STOP:
            return self.parse_stop()
        elif token.type == TokenType.TRON:
            return self.parse_tron()
        elif token.type == TokenType.TROFF:
            return self.parse_troff()
        elif token.type == TokenType.SYSTEM:
            return self.parse_system()
        elif token.type == TokenType.LIMITS:
            return self.parse_limits()
        elif token.type == TokenType.SHOWSETTINGS:
            return self.parse_showsettings()
        elif token.type == TokenType.SETSETTING:
            return self.parse_setsetting()
        elif token.type == TokenType.RUN:
            return self.parse_run()
        elif token.type == TokenType.LOAD:
            return self.parse_load()
        elif token.type == TokenType.SAVE:
            return self.parse_save()
        elif token.type == TokenType.MERGE:
            return self.parse_merge()
        elif token.type == TokenType.NEW:
            return self.parse_new()
        elif token.type == TokenType.DELETE:
            return self.parse_delete()
        elif token.type == TokenType.RENUM:
            return self.parse_renum()
        elif token.type == TokenType.FILES:
            return self.parse_files()
        elif token.type == TokenType.LIST:
            return self.parse_list()
        elif token.type == TokenType.STOP:
            return self.parse_stop()
        elif token.type == TokenType.CONT:
            return self.parse_cont()
        elif token.type == TokenType.STEP:
            return self.parse_step()
        elif token.type == TokenType.RANDOMIZE:
            return self.parse_randomize()
        elif token.type == TokenType.SWAP:
            return self.parse_swap()
        elif token.type == TokenType.CLEAR:
            return self.parse_clear()
        elif token.type == TokenType.OPTION:
            return self.parse_option()
        elif token.type == TokenType.WIDTH:
            return self.parse_width()
        elif token.type == TokenType.NULL:
            return self.parse_null()
        elif token.type == TokenType.POKE:
            return self.parse_poke()
        elif token.type == TokenType.OUT:
            return self.parse_out()
        elif token.type == TokenType.WAIT:
            return self.parse_wait()
        elif token.type == TokenType.CALL:
            return self.parse_call()

        # Settings commands
        elif token.type == TokenType.SET:
            return self.parse_set_setting()
        elif token.type == TokenType.SHOW:
            # Check if followed by SETTINGS
            if self.peek() and self.peek().type == TokenType.SETTINGS:
                return self.parse_show_settings()
            else:
                raise ParseError(f"SHOW must be followed by SETTINGS", token)
        elif token.type == TokenType.HELP:
            # Check if followed by SET
            if self.peek() and self.peek().type == TokenType.SET:
                return self.parse_help_setting()
            else:
                raise ParseError(f"HELP must be followed by SET for setting help", token)

        # Error handling
        elif token.type == TokenType.ERROR:
            return self.parse_error()
        elif token.type == TokenType.RESUME:
            return self.parse_resume()

        # MID$ statement (substring assignment)
        # Detect MID$ used as statement: MID$(var, start, len) = value
        elif token.type == TokenType.MID:
            # Look ahead to distinguish MID$ statement from MID$ function call
            # MID$ statement has pattern: MID$ ( ... ) =
            # MID$ function has pattern: MID$ ( ... ) in expression context
            # Note: The lexer tokenizes 'MID$' (including the $) as a single token with type TokenType.MID
            # Lookahead strategy: scan past balanced parentheses, check for = sign
            saved_pos = self.position
            is_statement = False
            try:
                self.advance()  # Skip MID token
                lparen = self.current()
                # The statement needs "MID$(" with no space: MID$ (A$,2)=X$ is a
                # Syntax error in MBASIC 5.21 (the function form allows the space).
                if (self.match(TokenType.LPAREN) and lparen.line == token.line
                        and lparen.column == token.column + len('MID$')):
                    # Scan to find matching RPAREN, tracking nested parentheses
                    paren_depth = 1
                    self.advance()  # Skip opening (
                    while not self.at_end_of_line() and paren_depth > 0:
                        if self.match(TokenType.LPAREN):
                            paren_depth += 1
                        elif self.match(TokenType.RPAREN):
                            paren_depth -= 1
                        self.advance()
                    # Check if next token is EQUAL (indicates MID$ assignment statement)
                    is_statement = self.match(TokenType.EQUAL)
            except (IndexError, ParseError):
                # Catch lookahead failures during MID$ statement detection
                # IndexError: if we run past end of tokens
                # ParseError: if malformed syntax encountered during lookahead
                # Position is restored below, so proper error will be reported later if needed
                pass
            # Restore position - either not a statement or error in lookahead
            self.position = saved_pos
            if is_statement:
                # This is MID$ statement, not function.  Parse it outside the
                # try, so its own errors (Missing operand) are not swallowed.
                return self.parse_mid_assignment()
            # MID$ at statement level without assignment pattern is an error
            # (MID$ function calls only valid in expression context)
            # A line cut short, MID$(A$,0,  still has its number arguments
            # range-checked by the binary, so read the statement form to
            # collect them (the error raised stays the generic one).
            partial = None
            try:
                self.parse_mid_assignment()
            except ParseError as e:
                partial = getattr(e, 'partial_calls', None)
            self.position = saved_pos
            error = ParseError(f"MID$ must be used as function (in expression) or assignment statement", token)
            if partial:
                error.partial_calls = partial
            raise error

        # Assignment (implicit LET)
        elif token.type == TokenType.IDENTIFIER:
            # Check if next token is = or ( (assignment)
            # Note: ( indicates array subscript like A%(0) = 99
            next_token = self.peek()
            if next_token and next_token.type in (TokenType.EQUAL, TokenType.LPAREN):
                return self.parse_assignment()
            else:
                # Not an assignment - this is an error
                raise ParseError(f"Unknown statement or command: '{token.value}'", token)

        # Unknown statement
        else:
            raise ParseError(f"Unexpected token in statement: {token.type.name}", token)

    # ========================================================================
    # Expression Parsing (Operator Precedence)
    # ========================================================================

    def parse_expression(self) -> ExpressionNode:
        """
        Parse expression with operator precedence

        Precedence (lowest to highest):
        1. Logical: IMP
        2. Logical: EQV
        3. Logical: XOR
        4. Logical: OR
        5. Logical: AND
        6. Logical: NOT
        7. Relational: =, <>, <, >, <=, >=
        8. Additive: +, -
        9. Multiplicative: *, /, \\, MOD
        10. Unary: -, +
        11. Power: ^
        12. Primary: numbers, strings, variables, functions, parentheses
        """
        return self.parse_imp()

    def parse_imp(self) -> ExpressionNode:
        """Parse IMP (implication) operator"""
        left = self.parse_eqv()

        while self.match(TokenType.IMP):
            op = self.advance()
            right = self.parse_eqv()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_eqv(self) -> ExpressionNode:
        """Parse EQV (equivalence) operator"""
        left = self.parse_xor()

        while self.match(TokenType.EQV):
            op = self.advance()
            right = self.parse_xor()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_xor(self) -> ExpressionNode:
        """Parse XOR operator"""
        left = self.parse_or()

        while self.match(TokenType.XOR):
            op = self.advance()
            right = self.parse_or()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_or(self) -> ExpressionNode:
        """Parse OR operator"""
        left = self.parse_and()

        while self.match(TokenType.OR):
            op = self.advance()
            right = self.parse_and()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_and(self) -> ExpressionNode:
        """Parse AND operator"""
        left = self.parse_not()

        while self.match(TokenType.AND):
            op = self.advance()
            right = self.parse_not()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_not(self) -> ExpressionNode:
        """Parse NOT operator (unary)"""
        if self.match(TokenType.NOT):
            op = self.advance()
            operand = self.parse_not()
            return UnaryOpNode(
                operator=op.type,
                operand=operand,
                line_num=op.line,
                column=op.column
            )

        return self.parse_relational()

    def parse_relational(self) -> ExpressionNode:
        """Parse relational operators: =, <>, <, >, <=, >="""
        left = self.parse_additive()

        relations = {
            '=': TokenType.EQUAL, '<': TokenType.LESS_THAN, '>': TokenType.GREATER_THAN,
            '<>': TokenType.NOT_EQUAL, '<=': TokenType.LESS_EQUAL, '=>': TokenType.GREATER_EQUAL,
            '<=>': TokenType.ANY_RELATION,
        }
        while self.current() and self.current().type in relations.values():
            op = self.current()
            signs = ''
            while self.current() and self.current().type in relations.values():
                signs += self.advance().value
            relation = relations.get(''.join(sorted(signs)))
            if relation is None:
                raise ParseError("Repeated sign in comparison", op)
            right = self.parse_additive()
            left = BinaryOpNode(
                operator=relation,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_additive(self) -> ExpressionNode:
        """Parse addition and subtraction: +, -"""
        left = self.parse_modulo()

        while self.match(TokenType.PLUS, TokenType.MINUS):
            op = self.advance()
            right = self.parse_modulo()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_modulo(self) -> ExpressionNode:
        """Parse MOD.

        MOD is not at the same level as * and / . MBASIC's operator table
        (bintrp.mac) gives * and / 124, \\ 123, MOD 122 and + and - 121 - four
        separate levels - so 12 MOD 5 * 2 is 12 MOD 10, which is 2, and not
        (12 MOD 5) * 2, which is 4.
        """
        left = self.parse_integer_division()

        while self.match(TokenType.MOD):
            op = self.advance()
            right = self.parse_integer_division()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_integer_division(self) -> ExpressionNode:
        """Parse integer division: \\ - looser than * and /, tighter than MOD.

        12 \\ 2 * 3 is 12 \\ 6, which is 2, not (12 \\ 2) * 3.
        """
        left = self.parse_multiplicative()

        while self.match(TokenType.BACKSLASH):
            op = self.advance()
            right = self.parse_multiplicative()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_multiplicative(self) -> ExpressionNode:
        """Parse multiplication and division: *, /"""
        left = self.parse_unary()

        while self.match(TokenType.MULTIPLY, TokenType.DIVIDE):
            op = self.advance()
            right = self.parse_unary()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_unary(self) -> ExpressionNode:
        """Parse unary operators: -, +"""
        if self.match(TokenType.MINUS, TokenType.PLUS):
            op = self.advance()
            operand = self.parse_unary()
            return UnaryOpNode(
                operator=op.type,
                operand=operand,
                line_num=op.line,
                column=op.column
            )

        return self.parse_power()

    def parse_power(self) -> ExpressionNode:
        """Parse exponentiation: ^ (left associative, as in MBASIC 5.21: 2^3^2 = 64)"""
        left = self.parse_primary()

        while self.match(TokenType.POWER):
            op = self.advance()
            right = self.parse_exponent()
            left = BinaryOpNode(
                operator=op.type,
                left=left,
                right=right,
                line_num=op.line,
                column=op.column
            )

        return left

    def parse_exponent(self) -> ExpressionNode:
        """
        Parse the operand to the right of ^.

        Measured on MBASIC 5.21:
        - a plain operand ends there, so 2^3^2 = (2^3)^2;
        - a minus takes the rest of the ^ chain: 2^-3^2 = 2^-(3^2);
        - a plus is ignored and the chain goes on: 2^+3^2 = (2^3)^2;
        - NOT reads its operand as it does anywhere else: 2^NOT 0=0 is 2^(NOT (0=0)).
        """
        if self.match(TokenType.MINUS):
            op = self.advance()
            if self.match(TokenType.NOT):
                operand = self.parse_not()
            else:
                operand = self.parse_unary()
            return UnaryOpNode(
                operator=op.type,
                operand=operand,
                line_num=op.line,
                column=op.column
            )
        if self.match(TokenType.PLUS):
            op = self.advance()
            return UnaryOpNode(
                operator=op.type,
                operand=self.parse_exponent(),
                line_num=op.line,
                column=op.column
            )
        if self.match(TokenType.NOT):
            return self.parse_not()
        return self.parse_primary()

    def parse_primary(self) -> ExpressionNode:
        """
        Parse primary expressions:
        - Numbers
        - Strings
        - Variables (with optional array subscripts)
        - Built-in functions
        - User-defined functions (FN name)
        - Parenthesized expressions
        """
        if self.at_end_of_tokens():
            raise ParseError("Unexpected end of input in expression")
        token = self.current()

        # Numbers
        if token.type == TokenType.NUMBER:
            self.advance()
            return NumberNode(
                value=float(token.value),
                # As written, when the lexer kept it: NumberNode.literal has
                # always been documented as the original text, and the type
                # suffix in it is what makes 1#/3# double precision.
                literal=token.value if token.literal_text is None else token.literal_text,
                line_num=token.line,
                column=token.column
            )

        # Strings
        elif token.type == TokenType.STRING:
            self.advance()
            return StringNode(
                value=token.value,
                line_num=token.line,
                column=token.column
            )

        elif token.type == TokenType.NOT:
            return self.parse_not()

        # Parenthesized expression
        elif token.type == TokenType.LPAREN:
            self.advance()
            expr = self.parse_expression()
            self.expect(TokenType.RPAREN)
            return expr

        # Variables and functions
        elif token.type == TokenType.IDENTIFIER:
            return self.parse_variable_or_function()

        # Built-in functions (keywords that are also functions)
        elif self.is_builtin_function(token.type):
            if token.type in (TokenType.TAB, TokenType.SPC):
                # TAB( and SPC( are PRINT items, never part of an expression
                # (measured: X=TAB(5) and PRINT TAB(2)+1 are not one call)
                raise ParseError("Syntax error", token)
            return self.parse_builtin_function()

        # FN (user-defined function call)
        elif token.type == TokenType.FN:
            return self.parse_fn_call()

        # ERR and ERL are system variables (integer type)
        elif token.type in (TokenType.ERR, TokenType.ERL):
            self.advance()
            return VariableNode(
                name=token.type.name,  # 'ERR' or 'ERL'
                type_suffix='%',       # Integer type
                subscripts=[],
                explicit_type_suffix=True,   # no DEFtype changes it
                line_num=token.line,
                column=token.column
            )

        else:
            raise ParseError(f"Unexpected token in expression: {token.type.name}", token)

    def parse_variable_or_function(self) -> ExpressionNode:
        """Parse variable reference or function call"""
        token = self.advance()
        if token.type == TokenType.ILLEGAL:
            raise ParseError("Syntax error", token)
        name = token.value  # Normalized lowercase name
        original_case = getattr(token, 'original_case', name)  # Original case from lexer

        # Extract type suffix and strip it from name
        type_suffix = self.get_type_suffix(name)
        explicit_type_suffix = False
        if type_suffix:
            name = name[:-1]  # Remove the suffix character from the name
            # Also strip from original case
            if original_case and len(original_case) > 0:
                original_case = original_case[:-1]
            explicit_type_suffix = True  # Suffix was in the original source
        else:
            # No explicit suffix - check DEF type map
            first_letter = name[0].lower()
            if name.startswith('fn') and len(name) > 2:
                # A user function is typed by the letter after FN
                first_letter = name[2].lower()
            if first_letter in self.def_type_map:
                var_type = self.def_type_map[first_letter]
                # Determine suffix based on DEF type
                if var_type == TypeInfo.STRING:
                    type_suffix = '$'
                elif var_type == TypeInfo.INTEGER:
                    type_suffix = '%'
                elif var_type == TypeInfo.DOUBLE:
                    type_suffix = '#'
                elif var_type == TypeInfo.SINGLE:
                    type_suffix = '!'
                # Note: We don't modify name here, just set type_suffix
                # explicit_type_suffix remains False (inferred from DEF)

        # Check for array subscripts or function arguments
        if self.match(TokenType.LPAREN):
            self.advance()

            # Parse arguments/subscripts
            args: List[ExpressionNode] = []
            while not self.match(TokenType.RPAREN):
                args.append(self.parse_expression())

                if self.match(TokenType.COMMA):
                    self.advance()
                elif not self.match(TokenType.RPAREN):
                    raise ParseError("Expected , or ) in function/array", self.current())

            self.expect(TokenType.RPAREN)

            # Determine if it's a user-defined function or array
            # User-defined functions start with "fn" (e.g., fna, fnd, fntest)
            if name.startswith('fn'):
                # It's a user-defined function call
                return FunctionCallNode(
                    name=name,
                    arguments=args,
                    type_suffix=type_suffix,
                    explicit_type_suffix=explicit_type_suffix,
                    line_num=token.line,
                    column=token.column,
                    def_types=dict(self.def_type_map)
                )
            else:
                # It's an array with subscripts
                return VariableNode(
                    name=name,
                    original_case=original_case,
                    type_suffix=type_suffix,
                    subscripts=args,
                    explicit_type_suffix=explicit_type_suffix,
                    line_num=token.line,
                    column=token.column
                )
        else:
            # Simple variable or parameterless function
            # Check if it's a user-defined function (starts with "fn")
            if name.startswith('fn'):
                # It's a parameterless user-defined function call
                return FunctionCallNode(
                    name=name,
                    arguments=[],
                    type_suffix=type_suffix,
                    explicit_type_suffix=explicit_type_suffix,
                    line_num=token.line,
                    column=token.column,
                    def_types=dict(self.def_type_map)
                )
            else:
                # Simple variable
                return VariableNode(
                    name=name,
                    original_case=original_case,
                    type_suffix=type_suffix,
                    subscripts=None,
                    explicit_type_suffix=explicit_type_suffix,
                    line_num=token.line,
                    column=token.column
                )

    def is_builtin_function(self, token_type: TokenType) -> bool:
        """Check if token type is a built-in function"""
        builtin_functions = {
            TokenType.ABS, TokenType.ATN, TokenType.COS, TokenType.SIN, TokenType.TAN,
            TokenType.EXP, TokenType.LOG, TokenType.SQR, TokenType.INT, TokenType.FIX,
            TokenType.RND, TokenType.LPOS, TokenType.SGN, TokenType.ASC, TokenType.VAL, TokenType.LEN,
            TokenType.PEEK, TokenType.INP, TokenType.USR, TokenType.VARPTR, TokenType.EOF_FUNC, TokenType.FRE,
            TokenType.LOC, TokenType.LOF, TokenType.POS, TokenType.TAB, TokenType.SPC,
            # String functions
            TokenType.LEFT, TokenType.RIGHT, TokenType.MID, TokenType.CHR, TokenType.STR,
            TokenType.INKEY, TokenType.INPUT_FUNC, TokenType.SPACE, TokenType.STRING_FUNC,
            TokenType.INSTR, TokenType.HEX, TokenType.OCT,
            # Type conversion
            TokenType.CINT, TokenType.CSNG, TokenType.CDBL,
            # Binary conversion
            TokenType.CVI, TokenType.CVS, TokenType.CVD,
            TokenType.MKI, TokenType.MKS, TokenType.MKD,
        }
        # Note: ERR and ERL are not functions, they are system variables
        return token_type in builtin_functions

    def _parse_usr_digit(self) -> int:
        """Read the digit after the reserved word USR: USR0 to USR9, "USR 4" too.

        The lexer ends the word USR before the digit.  No digit means USR0.
        A number that is not one digit (USR10) is left in place, so the
        caller fails with a Syntax error, as MBASIC does.
        """
        tok = self.current()
        if (tok and tok.type == TokenType.NUMBER and isinstance(tok.value, int)
                and not isinstance(tok.value, bool) and 0 <= tok.value <= 9):
            self.advance()
            return tok.value
        return 0

    def parse_builtin_function(self) -> FunctionCallNode:
        """Parse built-in function call"""
        func_token = self.advance()
        if func_token.type == TokenType.USR:
            self._parse_usr_digit()
        func_name = func_token.type.name

        # Map token names to actual function names
        # (Some tokens have _FUNC suffix to avoid conflicts)
        name_map = {
            'EOF_FUNC': 'EOF',
            'INPUT_FUNC': 'INPUT$',
            'STRING_FUNC': 'STRING$',
        }
        func_name = name_map.get(func_name, func_name)

        # RND can be called without parentheses - MBASIC 5.21 compatibility feature
        # Syntax: RND returns random in [0,1), RND(n) for seeding (n>0 same sequence, n<0 reseed, n=0 repeat)
        if func_token.type == TokenType.RND and not self.match(TokenType.LPAREN):
            # RND without parentheses - valid in MBASIC 5.21
            return FunctionCallNode(
                name=func_name,
                arguments=[],
                line_num=func_token.line,
                column=func_token.column
            )

        # INKEY$ can be called without parentheses - MBASIC 5.21 compatibility feature
        # Returns keyboard input character or "" if no key pressed
        if func_token.type == TokenType.INKEY and not self.match(TokenType.LPAREN):
            # INKEY$ without parentheses - valid in MBASIC 5.21
            return FunctionCallNode(
                name=func_name,
                arguments=[],
                line_num=func_token.line,
                column=func_token.column
            )

        # Expect opening parenthesis for other functions or RND/INKEY$ with args
        self.expect(TokenType.LPAREN)

        # Parse arguments
        args: List[ExpressionNode] = []
        trailing_comma = False
        try:
            stray_suffix = self._parse_call_arguments(func_name, args)
        except ParseError as e:
            self._note_partial_call(e, func_name, args)
            raise
        trailing_comma = bool(args) and self.tokens[self.position - 1].type == TokenType.COMMA

        self.expect(TokenType.RPAREN)

        # The binary reads the arguments as the call runs, so a wrong count is
        # a Syntax error when the line runs, after the arguments up to the
        # first one it cannot use. ABS(1,2) and LEFT$(A$) both measured; so
        # were RND() and INKEY$(), where the empty brackets are the error.
        low, high = BUILTIN_ARITY.get(func_name, (None, None))
        arity_error = len(args) if stray_suffix else None
        if low is not None:
            if len(args) > high:
                arity_error = high
            elif len(args) < low or trailing_comma:
                arity_error = len(args)

        return FunctionCallNode(
            name=func_name,
            arguments=args,
            line_num=func_token.line,
            column=func_token.column,
            arity_error=arity_error
        )

    @staticmethod
    def _note_partial_call(error: 'ParseError', name: str, args: list) -> None:
        """Remember the arguments read before a parse failure, innermost call first.

        The binary range-checks some number arguments as it reads them (see
        BUILTIN_ARG_RANGES), so MID$("A",0, with the line cut off is Illegal
        function call, not Missing operand. The bad statement evaluates these
        arguments first.
        """
        if name.rstrip('$') in BUILTIN_ARG_RANGES:
            if not hasattr(error, 'partial_calls'):
                error.partial_calls = []
            error.partial_calls.append((name, list(args)))

    def _parse_call_arguments(self, func_name, args):
        """The arguments of a built-in call, up to (not including) the ')'."""
        while not self.match(TokenType.RPAREN):
            # INPUT$(X[,[#]Y]) - the manual writes the file number with an
            # optional '#', and the help page's own example uses it:
            #     30 PRINT HEX$(ASC(INPUT$(1, #1)));
            # which failed to parse at all. It is a marker rather than an
            # operator, and the INPUT statement's parser drops it the same way.
            # Narrow to INPUT$ on purpose: '#' is also a double-precision type
            # suffix, and only this function documents the form.
            if args and func_name == 'INPUT$' and self.match(TokenType.HASH):
                self.advance()

            args.append(self.parse_expression())

            if self.match(TokenType.COMMA):
                self.advance()
            elif (self.defer_syntax_errors and self.match(TokenType.HASH, TokenType.ILLEGAL)
                  and self.peek() and self.peek().type == TokenType.RPAREN):
                # A stray suffix after an exponent fails when this call runs.
                # Earlier PRINT items can still raise their own errors.
                self.advance()
                return True
            elif not self.match(TokenType.RPAREN):
                raise ParseError(f"Expected , or ) in {func_name} function", self.current())
        return False

    def parse_fn_call(self) -> FunctionCallNode:
        """Parse user-defined function call (FN name)"""
        self.expect(TokenType.FN)

        name_token = self.expect(TokenType.IDENTIFIER)
        raw_name = name_token.value
        # Strip type suffix from the name (e.g., "ucase$" -> "ucase")
        type_suffix = self.get_type_suffix(raw_name)
        explicit_type_suffix = bool(type_suffix)
        if type_suffix:
            raw_name = raw_name[:-1]
        else:
            # An unsuffixed function is typed by its first letter, as FNA is
            type_suffix = self.split_name_and_suffix(raw_name)[1]
        func_name = "fn" + raw_name  # Use lowercase 'fn' to match function definitions

        # Parse arguments if present
        args: List[ExpressionNode] = []
        if self.match(TokenType.LPAREN):
            self.advance()

            while not self.match(TokenType.RPAREN):
                args.append(self.parse_expression())

                if self.match(TokenType.COMMA):
                    self.advance()
                elif not self.match(TokenType.RPAREN):
                    raise ParseError(f"Expected , or ) in FN call", self.current())

            self.expect(TokenType.RPAREN)

        return FunctionCallNode(
            name=func_name,
            arguments=args,
            line_num=name_token.line,
            column=name_token.column,
            type_suffix=type_suffix,
            explicit_type_suffix=explicit_type_suffix,
            def_types=dict(self.def_type_map)
        )

    def get_type_suffix(self, name: str) -> Optional[str]:
        """Extract type suffix from variable name"""
        if name and name[-1] in '$%!#':
            return name[-1]
        return None

    def split_name_and_suffix(self, name: str) -> tuple[str, Optional[str]]:
        """Split variable name into base name and type suffix

        With no explicit suffix the DEF type map supplies one, matching how
        variables are parsed elsewhere (see parse_variable). Without this,
        `DEFINT A-Z : INPUT J` produced a node with no suffix while `PRINT J`
        produced one carrying '%', so the two referred to different variables
        by the time they reached the compiler backends.

        Returns:
            (base_name, type_suffix) tuple. type_suffix is None only when the
            name has no explicit suffix and no DEF rule applies.

        Example:
            "A$" -> ("A", "$")
            "X"  -> ("X", None)          # no DEF rule for X
            "J"  -> ("J", "%")           # after DEFINT J
        """
        type_suffix = self.get_type_suffix(name)
        if type_suffix:
            return (name[:-1], type_suffix)

        first_letter = name[0].lower() if name else ''
        if first_letter in self.def_type_map:
            var_type = self.def_type_map[first_letter]
            if var_type == TypeInfo.STRING:
                return (name, '$')
            elif var_type == TypeInfo.INTEGER:
                return (name, '%')
            elif var_type == TypeInfo.DOUBLE:
                return (name, '#')
            elif var_type == TypeInfo.SINGLE:
                return (name, '!')

        return (name, None)

    def get_variable_type(self, name: str) -> str:
        """
        Determine variable type based on suffix or DEF statement

        Type precedence:
        1. Explicit suffix ($, %, !, #)
        2. DEF statement for first letter
        3. Default (SINGLE)
        """
        # Check for explicit type suffix
        if name and name[-1] in '$%!#':
            return TypeInfo.from_suffix(name[-1])

        # Check DEF type mapping
        # name[0] is already lowercase from lexer normalization
        first_letter = name[0]
        if first_letter in self.def_type_map:
            return self.def_type_map[first_letter]

        # Default to SINGLE
        return TypeInfo.SINGLE

    # ========================================================================
    # Statement Implementations (Stubs - to be filled in)
    # ========================================================================

    def parse_remark(self) -> RemarkStatementNode:
        """Parse REM, REMARK, or APOSTROPHE comment statement

        The lexer already captured the comment text in the token value.
        """
        token = self.advance()

        # Comment text is stored in token.value by the lexer
        comment_text = token.value if isinstance(token.value, str) else ""

        # Preserve the original comment syntax
        comment_type = token.type.name  # "REM", "REMARK", or "APOSTROPHE"

        return RemarkStatementNode(
            text=comment_text,
            comment_type=comment_type,
            line_num=token.line,
            column=token.column
        )

    def parse_print(self):
        """Parse PRINT or ? statement

        Syntax:
            PRINT expr1, expr2          - Print to screen
            PRINT #filenum, expr1       - Print to file
            PRINT USING format$; expr1  - Formatted print to screen
            PRINT #filenum, USING format$; expr1 - Formatted print to file
        """
        token = self.advance()

        # Check for file number: PRINT #n, ...
        file_number = None
        if self.match(TokenType.HASH):
            self.advance()  # Skip #
            file_number = self.parse_expression()
            # Optionally consume comma after file number
            # Note: MBASIC 5.21 typically requires comma (PRINT #1, "text").
            # Our parser makes the comma optional for compatibility with BASIC variants
            # that allow PRINT #1; "text" or PRINT #1 "text".
            # If semicolon appears instead of comma, it will be treated as an item
            # separator in the expression list below (not as a file number separator).
            if self.match(TokenType.COMMA):
                self.advance()

        # Check for USING keyword
        if self.match(TokenType.USING):
            return self.parse_print_using(token, file_number)

        expressions: List[ExpressionNode] = []
        separators: List[str] = []
        implied_separators: Set[int] = set()
        after_expression = False    # was the last thing parsed an expression?

        # separators[i] is the separator after expressions[i], so the two
        # lists stay aligned. A separator with no expression in front of it
        # (PRINT ,X and PRINT A,,B) gets an empty string to sit after, and two
        # expressions side by side (PRINT "A" "B") get an implied ';'.
        while not self.at_end_of_line() and not self.match(TokenType.COLON) and not self.match(TokenType.ELSE) and not self.match(TokenType.REM, TokenType.REMARK, TokenType.APOSTROPHE):
            # Check for separator first
            if self.match(TokenType.SEMICOLON, TokenType.COMMA):
                if not after_expression:
                    expressions.append(StringNode(value="", line_num=token.line, column=token.column, implicit=True))
                separators.append(';' if self.match(TokenType.SEMICOLON) else ',')
                after_expression = False
                self.advance()
                continue

            if after_expression:
                implied_separators.add(len(separators))
                separators.append(';')
            if self.match(TokenType.USING):
                formatted = self.parse_print_using(token, file_number)
                formatted.prefix = PrintStatementNode(expressions, separators, implied_separators=implied_separators)
                return formatted
            if after_expression and self.match(TokenType.HASH, TokenType.ILLEGAL):
                # Leave a stray suffix for the deferred error after this item.
                break
            expr = self._parse_print_item()
            expressions.append(expr)
            after_expression = True

        # Add newline if there's no trailing separator
        # Logic: After parsing N expressions, we have either N-1 or N separators.
        # - N-1 separators: No trailing separator after last expression → add newline
        # - N separators: Trailing separator after last expression → no newline
        # Examples: "PRINT A;B;C" has 3 expressions, 2 separators (no trailing) → adds \n
        #           "PRINT A;B;C;" has 3 expressions, 3 separators (trailing ;) → no \n
        if len(separators) < len(expressions):
            separators.append('\n')

        return PrintStatementNode(
            expressions=expressions,
            separators=separators,
            file_number=file_number,
            line_num=token.line,
            column=token.column,
            implied_separators=implied_separators
        )

    def _parse_print_item(self):
        """One item of a PRINT or LPRINT list: TAB(n), SPC(n), or an expression.

        TAB and SPC are items of their own: PRINT TAB(2)+1 is TAB(2) followed by
        the item +1, as on the binary.
        """
        if self.match(TokenType.TAB, TokenType.SPC):
            return self.parse_builtin_function()
        return self.parse_expression()

    def parse_print_using(self, print_token, file_number) -> PrintUsingStatementNode:
        """Parse PRINT USING statement

        Syntax:
            PRINT USING format$; expr1; expr2
            PRINT #filenum, USING format$; expr1

        The format string is parsed as an expression, allowing:
        - String literals: PRINT USING "###.##"; X
        - String variables: PRINT USING F$; X
        - Any expression that evaluates to a string

        Note: Semicolon after format string is required (separates format from value list).
        """
        # Advance past USING keyword
        self.advance()

        # Parse format string as an expression (literal, variable, or computed)
        format_string = self.parse_expression()

        # Expect semicolon after format string
        if not self.match(TokenType.SEMICOLON):
            raise ParseError(f"Expected ';' after PRINT USING format string at line {self.current().line}")
        self.advance()

        # Parse the value list. Either delimiter will do - PRINUS accepts a
        # comma as readily as a semicolon, and neither does anything beyond
        # separating, so PRINT USING "###"; 1, 2 prints "  1  2" exactly as
        # the semicolon form does. A comma here was a syntax error.
        expressions: List[ExpressionNode] = []
        trailing_separator = False
        bad_separator = False

        while not self.at_end_of_statement() and not self.match(TokenType.ELSE):
            if self.match(TokenType.SEMICOLON, TokenType.COMMA):
                if not self.defer_syntax_errors:
                    raise ParseError("Expected a value in PRINT USING", self.current())
                # Preserve the point of failure so preceding fields still print.
                bad_separator = True
                self._syntax_error_statement()
                break
            expressions.append(self.parse_expression())
            trailing_separator = False
            if self.match(TokenType.SEMICOLON, TokenType.COMMA):
                self.advance()
                trailing_separator = True
            elif not self.at_end_of_statement() and not self.match(TokenType.ELSE):
                if not self.defer_syntax_errors:
                    raise ParseError("Expected a separator in PRINT USING", self.current())
                bad_separator = True
                self._syntax_error_statement()
                break

        return PrintUsingStatementNode(
            format_string=format_string,
            expressions=expressions,
            file_number=file_number,
            trailing_separator=trailing_separator,
            bad_separator=bad_separator,
            line_num=print_token.line,
            column=print_token.column
        )

    def parse_lprint(self) -> LprintStatementNode:
        """Parse LPRINT statement - print to line printer

        Syntax:
            LPRINT expr1, expr2         - Print to printer
            LPRINT #filenum, expr1      - Print to file
        """
        token = self.advance()

        # Check for file number: LPRINT #n, ...
        file_number = None
        if self.match(TokenType.HASH):
            self.advance()  # Skip #
            file_number = self.parse_expression()
            # Expect comma after file number
            if self.match(TokenType.COMMA):
                self.advance()

        expressions: List[ExpressionNode] = []
        separators: List[str] = []

        while not self.at_end_of_line() and not self.match(TokenType.COLON) and not self.match(TokenType.ELSE):
            # Check for separator first
            if self.match(TokenType.SEMICOLON):
                separators.append(';')
                self.advance()
                # Check if more expressions follow
                if self.at_end_of_line() or self.match(TokenType.COLON) or self.match(TokenType.ELSE):
                    break
                continue
            elif self.match(TokenType.COMMA):
                separators.append(',')
                self.advance()
                # Check if more expressions follow
                if self.at_end_of_line() or self.match(TokenType.COLON) or self.match(TokenType.ELSE):
                    break
                continue

            # Parse expression
            expr = self._parse_print_item()
            expressions.append(expr)

        # Add newline if there's no trailing separator
        # Separator count vs expression count:
        # - If separators < expressions: no trailing separator, add newline
        # - If separators >= expressions: has trailing separator, no newline added
        # Examples: "LPRINT A;B;C" has 2 separators for 3 items (no trailing sep, adds \n)
        #           "LPRINT A;B;C;" has 3 separators for 3 items (trailing sep, no \n)
        #           "LPRINT ;" has 1 separator for 0 items (trailing sep, no \n)
        if len(separators) < len(expressions):
            separators.append('\n')

        return LprintStatementNode(
            expressions=expressions,
            separators=separators,
            file_number=file_number,
            line_num=token.line,
            column=token.column
        )

    def parse_input(self) -> InputStatementNode:
        """Parse INPUT statement

        Syntax:
            INPUT var1, var2           - Read from keyboard
            INPUT "prompt"; var1       - Read with prompt
            INPUT "prompt", var1       - Read with prompt (comma suppresses ?)
            INPUT; var1                - Read without ? prompt (semicolon variant)
            INPUT; "prompt"; var1      - Read with prompt, no default ?
            INPUT #filenum, var1       - Read from file
            INPUT "prompt";LINE var$   - Read entire line including commas

        Note: The semicolon immediately after INPUT keyword (INPUT;) suppresses
        the default '?' prompt. The LINE modifier allows reading an entire line
        including commas without treating them as delimiters.
        """
        token = self.advance()

        # Check for semicolon immediately after INPUT (suppresses ? prompt)
        # Syntax: INPUT;"prompt"; var  or  INPUT; var
        suppress_question = False
        if self.match(TokenType.SEMICOLON):
            suppress_question = True
            self.advance()

        # Check for file number: INPUT #n, ...
        file_number = None
        if self.match(TokenType.HASH):
            self.advance()  # Skip #
            file_number = self.parse_expression()
            # Expect comma after file number
            if self.match(TokenType.COMMA):
                self.advance()

        # Optional prompt string (only for keyboard input, not file input)
        prompt = None
        prompt_comma = False
        if file_number is None and self.match(TokenType.STRING):
            prompt = StringNode(
                value=self.advance().value,
                line_num=token.line,
                column=token.column
            )
            # Consume separator after prompt (comma or semicolon)
            # Note: In MBASIC 5.21, the SEPARATOR AFTER PROMPT affects "?" display:
            # Semicolon after prompt: INPUT "Name"; X  displays "Name? " (shows '?')
            # Comma after prompt:    INPUT "Name", X  displays "Name " (suppresses '?')
            # This is different from suppressing '?' ENTIRELY, which requires:
            # INPUT; (semicolon IMMEDIATELY after INPUT keyword with NO prompt).
            # See suppress_question flag above for that behavior.
            if self.match(TokenType.SEMICOLON):
                self.advance()
            elif self.match(TokenType.COMMA):
                prompt_comma = True
                self.advance()

        # Check for LINE modifier (e.g., INPUT "prompt";LINE var$)
        # LINE allows input of entire line including commas
        # Note: The lexer tokenizes LINE keyword as LINE_INPUT token both when standalone
        # (LINE INPUT statement) and when used as modifier (INPUT...LINE). The parser
        # distinguishes these cases by context - LINE INPUT is a statement, INPUT...LINE
        # uses LINE as a modifier within the INPUT statement.
        line_mode = False
        if self.match(TokenType.LINE_INPUT):
            line_mode = True
            self.advance()

        # Parse variable list
        variables: List[VariableNode] = []
        while not self.at_end_of_statement():
            var_token = self.expect(TokenType.IDENTIFIER)

            # Check for array subscripts
            subscripts = None
            if self.match(TokenType.LPAREN):
                self.advance()
                subscripts = []

                # Parse subscript expressions
                while not self.match(TokenType.RPAREN):
                    subscripts.append(self.parse_expression())

                    if self.match(TokenType.COMMA):
                        self.advance()
                    elif not self.match(TokenType.RPAREN):
                        raise ParseError("Expected , or ) in array subscript", self.current())

                self.expect(TokenType.RPAREN)

            # Extract type suffix and strip from name
            var_name, type_suffix = self.split_name_and_suffix(var_token.value)

            variables.append(VariableNode(
                name=var_name,
                type_suffix=type_suffix,
                subscripts=subscripts,
                explicit_type_suffix=var_token.value[-1] in '$%!#',
                line_num=var_token.line,
                column=var_token.column
            ))

            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        return InputStatementNode(
            prompt=prompt,
            variables=variables,
            file_number=file_number,
            suppress_question=suppress_question,
            prompt_comma=prompt_comma,
            line_num=token.line,
            column=token.column
        )

    def parse_let(self) -> LetStatementNode:
        """Parse LET statement"""
        token = self.advance()
        return self.parse_assignment_impl(token)

    def parse_assignment(self) -> LetStatementNode:
        """Parse implicit assignment (without LET keyword)"""
        token = self.current()
        return self.parse_assignment_impl(token)

    def parse_assignment_impl(self, start_token: Token) -> LetStatementNode:
        """Parse assignment statement"""
        # Parse variable (may have array subscripts)
        var = self.parse_variable_or_function()

        if not isinstance(var, VariableNode):
            raise ParseError("Expected variable in assignment", start_token)

        # Expect = sign
        self.expect(TokenType.EQUAL)

        # Parse expression
        expr = self.parse_expression()

        return LetStatementNode(
            variable=var,
            expression=expr,
            line_num=start_token.line,
            column=start_token.column
        )

    def parse_goto(self) -> GotoStatementNode:
        """Parse GOTO statement"""
        token = self.advance()

        # GOTO target can be NUMBER or LINE_NUMBER token
        line_num_token = self.current()
        if line_num_token and line_num_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
            self.advance()
            line_number = int(line_num_token.value)
        else:
            raise ParseError("Expected line number after GOTO", line_num_token)

        return GotoStatementNode(
            line_number=line_number,
            line_num=token.line,
            column=token.column
        )

    def parse_gosub(self) -> GosubStatementNode:
        """Parse GOSUB statement"""
        token = self.advance()

        # GOSUB target can be NUMBER or LINE_NUMBER token
        line_num_token = self.current()
        if line_num_token and line_num_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
            self.advance()
            line_number = int(line_num_token.value)
        else:
            raise ParseError("Expected line number after GOSUB", line_num_token)

        return GosubStatementNode(
            line_number=line_number,
            line_num=token.line,
            column=token.column
        )

    def parse_return(self) -> ReturnStatementNode:
        """Parse RETURN statement"""
        token = self.advance()

        if not self.at_end_of_statement() and not self.match(TokenType.ELSE):
            raise ParseError("Unexpected operand after RETURN", self.current())
        return ReturnStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_end(self) -> EndStatementNode:
        """Parse END statement"""
        token = self.advance()

        return EndStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_tron(self) -> TronStatementNode:
        """Parse TRON statement"""
        token = self.advance()

        return TronStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_troff(self) -> TroffStatementNode:
        """Parse TROFF statement"""
        token = self.advance()

        return TroffStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_system(self) -> SystemStatementNode:
        """Parse SYSTEM statement"""
        token = self.advance()

        return SystemStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_limits(self) -> LimitsStatementNode:
        """Parse LIMITS statement"""
        token = self.advance()

        return LimitsStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_showsettings(self) -> ShowSettingsStatementNode:
        """Parse SHOWSETTINGS statement

        Syntax:
            SHOWSETTINGS          - Show all settings
            SHOWSETTINGS pattern  - Show settings matching pattern

        Args:
            pattern: Optional string expression to filter which settings to display
        """
        token = self.advance()

        # Check for optional pattern expression
        pattern_expr = None
        if not self.is_at_end() and self.current_token().type not in (TokenType.COLON, TokenType.NEWLINE, TokenType.EOF):
            pattern_expr = self.parse_expression()

        return ShowSettingsStatementNode(
            pattern=pattern_expr,
            line_num=token.line,
            column=token.column
        )

    def parse_setsetting(self) -> SetSettingStatementNode:
        """Parse SETSETTING statement

        Syntax:
            SETSETTING setting_name value

        Args:
            setting_name: String expression identifying the setting (e.g., "auto_number")
            value: Expression to evaluate and assign to the setting
        """
        token = self.advance()

        # Parse setting_name (typically a string expression like "auto_number")
        setting_name_expr = self.parse_expression()

        # Parse value expression
        value_expr = self.parse_expression()

        return SetSettingStatementNode(
            setting_name=setting_name_expr,
            value=value_expr,
            line_num=token.line,
            column=token.column
        )

    def parse_chain(self) -> ChainStatementNode:
        """Parse CHAIN statement

        Syntax:
            CHAIN [MERGE] filename$ [, [line_number] [, ALL] [, DELETE range]]
        """
        token = self.advance()

        # Check for MERGE option
        merge = False
        if self.match(TokenType.MERGE):
            merge = True
            self.advance()

        # Parse filename expression (must be string)
        filename = self.parse_expression()

        # Optional: starting line number
        start_line = None
        all_flag = False
        delete_range = None

        if self.match(TokenType.COMMA):
            self.advance()

            # Check for line number (optional - can be empty)
            if not self.match(TokenType.COMMA) and not self.match(TokenType.ALL) and not self.match(TokenType.DELETE):
                start_line = self.parse_expression()

            # Check for ALL option
            if self.match(TokenType.COMMA):
                self.advance()

            if self.match(TokenType.ALL):
                all_flag = True
                self.advance()

            # Check for DELETE option
            if self.match(TokenType.COMMA):
                self.advance()

            if self.match(TokenType.DELETE):
                self.advance()
                # Parse range: start_line-end_line. The minus separates the
                # two numbers; parse_expression would read 100-110 as the
                # difference -10 and lose the range.
                if not self.match(TokenType.NUMBER):
                    raise ParseError("Expected line number after DELETE", self.current())
                start_token = self.advance()
                delete_start = NumberNode(value=start_token.value, literal=str(start_token.value),
                                          line_num=start_token.line, column=start_token.column)
                if self.match(TokenType.MINUS):
                    self.advance()
                    if not self.match(TokenType.NUMBER):
                        raise ParseError("Expected line number after '-'", self.current())
                    end_token = self.advance()
                    delete_end = NumberNode(value=end_token.value, literal=str(end_token.value),
                                            line_num=end_token.line, column=end_token.column)
                    delete_range = (delete_start, delete_end)

        self._require_command_end()
        return ChainStatementNode(
            filename=filename,
            start_line=start_line,
            merge=merge,
            all_flag=all_flag,
            delete_range=delete_range,
            line_num=token.line,
            column=token.column
        )

    def _require_command_end(self):
        """Check the rest of a command before it can replace or delete lines."""
        if not self.at_end_of_statement() and not self.match(TokenType.ELSE):
            raise ParseError("Unexpected text after command", self.current())

    def _read_run_flag(self):
        """Read the optional ,R of RUN and LOAD."""
        if not self.match(TokenType.COMMA):
            return False
        self.advance()
        flag = self.expect(TokenType.IDENTIFIER)
        if flag.value.upper() != 'R':
            raise ParseError("Expected R after comma", flag)
        return True

    def parse_run(self) -> RunStatementNode:
        """Parse RUN statement

        Syntax:
            RUN                - Restart current program from beginning
            RUN line_number    - Start execution at specific line number
            RUN "filename"     - Load and run another program file
        """
        token = self.advance()

        target = None

        if not self.at_end_of_statement() and not self.match(TokenType.ELSE):
            target = self.parse_expression()
            # ASCII files close all channels even with ,R.
            self._read_run_flag()
        self._require_command_end()

        return RunStatementNode(
            target=target,
            line_num=token.line,
            column=token.column
        )

    def parse_load(self) -> LoadStatementNode:
        """Parse LOAD statement

        Syntax:
            LOAD "filename"    - Load program file
            LOAD "filename",R  - Load and run program file
        """
        token = self.advance()

        # Parse filename expression (must be string)
        filename = self.parse_expression()

        run_flag = self._read_run_flag()
        self._require_command_end()

        return LoadStatementNode(
            filename=filename,
            run_flag=run_flag,
            line_num=token.line,
            column=token.column
        )

    def parse_save(self) -> SaveStatementNode:
        """Parse SAVE statement

        Syntax:
            SAVE "filename"    - Save program file
            SAVE "filename",A  - Save as ASCII text
        """
        token = self.advance()

        # Parse filename expression (must be string)
        filename = self.parse_expression()

        # Check for optional ,A flag
        ascii_flag = False
        if self.match(TokenType.COMMA):
            self.advance()
            # Expect A identifier
            if self.match(TokenType.IDENTIFIER):
                a_token = self.advance()
                if a_token.value.upper() == 'A':
                    ascii_flag = True
                else:
                    raise ParseError(f"Expected A after comma in SAVE, got {a_token.value}", a_token)
            else:
                raise ParseError("Expected A after comma in SAVE", self.current())

        return SaveStatementNode(
            filename=filename,
            ascii_flag=ascii_flag,
            line_num=token.line,
            column=token.column
        )

    def parse_merge(self) -> MergeStatementNode:
        """Parse MERGE statement

        Syntax:
            MERGE "filename"   - Merge program from file
        """
        token = self.advance()

        # Parse filename expression (must be string)
        filename = self.parse_expression()

        self._require_command_end()
        return MergeStatementNode(
            filename=filename,
            line_num=token.line,
            column=token.column
        )

    def parse_new(self) -> NewStatementNode:
        """Parse NEW statement

        Syntax:
            NEW    - Clear program and variables
        """
        token = self.advance()

        return NewStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_randomize(self) -> RandomizeStatementNode:
        """
        Parse RANDOMIZE statement

        Syntax:
            RANDOMIZE           - Use timer as seed
            RANDOMIZE seed      - Use specific seed value
            RANDOMIZE(seed)     - With parentheses
        """
        token = self.advance()

        seed = None

        # Check if there's a seed value
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Parse seed expression
            seed = self.parse_expression()

        return RandomizeStatementNode(
            seed=seed,
            line_num=token.line,
            column=token.column
        )

    def parse_delete(self) -> DeleteStatementNode:
        """Keep an omitted final line distinct from a single-line deletion."""
        token = self.advance()

        def endpoint():
            if not self.match(TokenType.NUMBER):
                return None
            number = self.advance()
            literal = number.literal_text or str(number.value)
            if literal != '.' and not literal.isdigit():
                raise ParseError("Expected a line number", number)
            return NumberNode(value=number.value, literal=literal,
                              line_num=number.line, column=number.column)

        start = endpoint()
        if self.match(TokenType.MINUS):
            self.advance()
            end = endpoint()
        else:
            end = start
        self._require_command_end()
        return DeleteStatementNode(start=start, end=end, line_num=token.line, column=token.column)

    def parse_renum(self) -> RenumStatementNode:
        """Parse RENUM statement

        Syntax:
            RENUM                              - Renumber starting at 10, increment 10
            RENUM new_start                    - Renumber starting at new_start, increment 10
            RENUM new_start,old_start          - Renumber from old_start onwards
            RENUM new_start,old_start,increment - Full control over renumbering

        Parameters can be omitted using commas:
            RENUM 100,,20  - new_start=100, old_start=0 (default), increment=20
            RENUM ,50,20   - new_start=10 (default), old_start=50, increment=20
        """
        token = self.advance()

        new_start = None
        old_start = None
        increment = None

        # Check if there are arguments
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Parse new_start (unless leading comma)
            if not self.match(TokenType.COMMA):
                new_start = self.parse_expression()

            # Check for comma and old_start
            if self.match(TokenType.COMMA):
                self.advance()
                # Parse old_start (unless another comma or end of line)
                if not self.at_end_of_line() and not self.match(TokenType.COLON) and not self.match(TokenType.COMMA):
                    old_start = self.parse_expression()

                # Check for comma and increment
                if self.match(TokenType.COMMA):
                    self.advance()
                    if not self.at_end_of_line() and not self.match(TokenType.COLON):
                        increment = self.parse_expression()

        return RenumStatementNode(
            new_start=new_start,
            old_start=old_start,
            increment=increment,
            line_num=token.line,
            column=token.column
        )

    def parse_files(self) -> FilesStatementNode:
        """Parse FILES statement

        Syntax:
            FILES            - List all .bas files
            FILES filespec   - List files matching pattern
        """
        token = self.advance()

        filespec = None

        # Check if there's a filespec argument
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            filespec = self.parse_expression()

        return FilesStatementNode(
            filespec=filespec,
            line_num=token.line,
            column=token.column
        )

    def parse_list(self) -> ListStatementNode:
        """Parse LIST statement

        Syntax:
            LIST             - List all lines
            LIST line        - List single line
            LIST start-end   - List range of lines
            LIST -end        - List from beginning to end
            LIST start-      - List from start to end
        """
        token = self.advance()

        # Parse the range similar to DELETE
        start = None
        end = None
        single_line = False

        # Check if there are any arguments
        if self.at_end_of_line() or self.match(TokenType.COLON):
            # LIST with no arguments - list all
            return ListStatementNode(
                start=None,
                end=None,
                single_line=False,
                line_num=token.line,
                column=token.column
            )

        # Check if starts with minus (LIST -end)
        if self.match(TokenType.MINUS):
            self.advance()
            if self.match(TokenType.NUMBER):
                end_token = self.advance()
                end = NumberNode(value=end_token.value, literal=str(end_token.value), line_num=end_token.line, column=end_token.column)
        else:
            # Parse start as a number
            if self.match(TokenType.NUMBER):
                start_token = self.advance()
                start = NumberNode(value=start_token.value, literal=str(start_token.value), line_num=start_token.line, column=start_token.column)

                # Check for minus (range)
                if self.match(TokenType.MINUS):
                    self.advance()
                    # Check if there's an end value
                    if self.match(TokenType.NUMBER):
                        end_token = self.advance()
                        end = NumberNode(value=end_token.value, literal=str(end_token.value), line_num=end_token.line, column=end_token.column)
                    # If no end after dash, it means "start to end of program"
                else:
                    # No dash means single line
                    single_line = True
                    end = start

        return ListStatementNode(
            start=start,
            end=end,
            single_line=single_line,
            line_num=token.line,
            column=token.column
        )

    def parse_stop(self) -> StopStatementNode:
        """Parse STOP statement

        Syntax: STOP

        STOP halts program execution and returns to interactive mode,
        preserving all state (variables, call stack, loop stack).
        """
        token = self.advance()
        return StopStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_cont(self) -> ContStatementNode:
        """Parse CONT statement

        Syntax: CONT

        CONT resumes execution after a STOP or Break (Ctrl+C).
        """
        token = self.advance()
        return ContStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_step(self):
        """Parse STEP statement (debug command)

        Syntax: STEP [count]

        STEP executes one or more statements in debug mode.
        """
        token = self.advance()
        count = None

        # Check if there's a count argument
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            next_token = self.peek()
            if next_token and next_token.type == TokenType.NUMBER:
                count_token = self.advance()
                count = int(count_token.value)

        from src.ast_nodes import StepStatementNode
        return StepStatementNode(
            count=count,
            line_num=token.line,
            column=token.column
        )

    # Additional statement parsers would go here...
    # (IF, FOR, NEXT, WHILE, WEND, DIM, etc.)
    # These follow similar patterns to the above

    # Placeholder implementations for remaining statements
    def _parse_else_statements(self) -> List[StatementNode]:
        """Parse the statements of an ELSE clause: in MBASIC the clause runs to the end of the line,
        so 'ELSE FOR I=1 TO 2:PRINT I:NEXT:PRINT "b"' holds all four statements."""
        statements: List[StatementNode] = []
        saved_in_else = getattr(self, '_in_else', False)
        self._in_else = True
        try:
            while True:
                stmt = self._parse_statement_or_defer()
                if stmt:
                    statements.append(stmt)
                if self.match(TokenType.COLON):
                    self.advance()
                    if self.at_end_of_line():
                        break
                    continue
                break
        finally:
            self._in_else = saved_in_else
        return statements

    def parse_if(self) -> IfStatementNode:
        """
        Parse IF statement

        Syntax variations:
        - IF condition THEN statement
        - IF condition THEN line_number
        - IF condition THEN line_number ELSE line_number (or :ELSE with lookahead)
        - IF condition THEN statement : statement
        - IF condition THEN statement ELSE statement
        - IF condition GOTO line_number

        Note: :ELSE syntax requires lookahead to distinguish from statement separator colon
        """
        token = self.advance()

        # Parse condition
        condition = self.parse_expression()

        if self.match(TokenType.COMMA):
            self.advance()

        # Check for THEN or GOTO
        then_line_number = None
        then_statements: List[StatementNode] = []
        else_line_number = None
        else_statements: Optional[List[StatementNode]] = None

        if self.match(TokenType.THEN):
            then_token = self.advance()

            # Check if THEN is followed by line number
            if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                then_line_number = int(self.advance().value)

                # Allow optional REM after THEN line_number (without colon)
                # Syntax: IF condition THEN 100 REM comment
                if self.match(TokenType.REM, TokenType.REMARK):
                    # REM consumes rest of line, we're done
                    self.parse_remark()
                    # Don't check for ELSE since REM consumed the line
                # Check for ELSE after THEN line_number
                # Can be either :ELSE or just ELSE (without colon)
                elif self.match(TokenType.COLON):
                    # Peek ahead to see if ELSE follows the colon
                    saved_pos = self.position
                    self.advance()  # Temporarily skip colon
                    if self.match(TokenType.ELSE):
                        # Yes, this is :ELSE syntax - consume both
                        self.advance()  # Skip ELSE
                        # Check if ELSE is followed by line number or statement
                        if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                            else_line_number = int(self.advance().value)
                        else:
                            # Parse else statement(s)
                            else_statements = self._parse_else_statements()
                    else:
                        # Not :ELSE, restore position to before colon
                        self.position = saved_pos
                elif self.match(TokenType.ELSE):
                    # ELSE without colon: IF...THEN line ELSE ...
                    self.advance()  # Skip ELSE
                    # Check if ELSE is followed by line number or statement
                    if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                        else_line_number = int(self.advance().value)
                    else:
                        # Parse else statement(s)
                        else_statements = self._parse_else_statements()
            else:
                # Parse statements until end of line or ELSE
                # Pattern: IF cond THEN stmt1 :stmt2 :stmt3 ELSE stmt4
                # or: IF cond THEN stmt1 :stmt2 :ELSE stmt3
                while not self.at_end_of_line() and not self.match(TokenType.ELSE):
                    stmt = self._parse_statement_or_defer()
                    if stmt:
                        then_statements.append(stmt)

                    # Check what comes next
                    if self.match(TokenType.COLON):
                        # Peek ahead to see if ELSE follows the colon
                        saved_pos = self.position
                        self.advance()  # Temporarily skip colon
                        if self.match(TokenType.ELSE):
                            # Yes, this is :ELSE syntax
                            self.advance()  # Skip ELSE
                            # Check if ELSE is followed by line number or statement
                            if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                                else_line_number = int(self.advance().value)
                            else:
                                # Parse else statement(s)
                                else_statements = self._parse_else_statements()
                            break  # Done with THEN clause
                        else:
                            # Not :ELSE, just a statement separator - continue loop
                            self.position = saved_pos
                            self.advance()  # Skip the colon
                    elif self.match(TokenType.ELSE):
                        # ELSE without preceding colon
                        self.advance()  # Skip ELSE
                        # Check if ELSE is followed by line number or statement
                        if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                            else_line_number = int(self.advance().value)
                        else:
                            # Parse else statement(s)
                            else_statements = self._parse_else_statements()
                        break  # Done with THEN clause
                    else:
                        # No more statements
                        break

        elif self.match(TokenType.GOTO):
            # IF condition GOTO line_number [ELSE ...] (alternate syntax)
            self.advance()
            line_token = self.current()
            if line_token and line_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
                then_line_number = int(self.advance().value)

                # Check for ELSE clause after GOTO line_number
                if self.match(TokenType.ELSE):
                    self.advance()  # Skip ELSE
                    # Check if ELSE is followed by line number or statement
                    if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
                        else_line_number = int(self.advance().value)
                    else:
                        # Parse else statement(s)
                        else_statements = self._parse_else_statements()
            else:
                raise ParseError("Expected line number after GOTO", line_token)

        else:
            raise ParseError(f"Expected THEN or GOTO after IF condition", self.current())

        return IfStatementNode(
            condition=condition,
            then_statements=then_statements,
            then_line_number=then_line_number,
            else_statements=else_statements,
            else_line_number=else_line_number,
            line_num=token.line,
            column=token.column
        )

    def parse_for(self) -> ForStatementNode:
        """
        Parse FOR statement

        Syntax: FOR variable = start TO end [STEP step]
        """
        token = self.advance()

        # Check if we have a proper variable or just a number (malformed)
        var_token = self.current()
        if var_token and var_token.type == TokenType.IDENTIFIER:
            self.advance()
            # Extract type suffix and strip from name
            var_name, type_suffix = self.split_name_and_suffix(var_token.value)

            # If no explicit suffix, check DEF type map
            if not type_suffix:
                first_letter = var_name[0].lower()
                if first_letter in self.def_type_map:
                    var_type = self.def_type_map[first_letter]
                    # Determine suffix based on DEF type
                    # Note: This method modifies type_suffix variable (unlike parse_dim which
                    # modifies the name directly). Both approaches are functionally equivalent.
                    if var_type == TypeInfo.STRING:
                        type_suffix = '$'
                    elif var_type == TypeInfo.INTEGER:
                        type_suffix = '%'
                    elif var_type == TypeInfo.DOUBLE:
                        type_suffix = '#'
                    elif var_type == TypeInfo.SINGLE:
                        type_suffix = '!'

            variable = VariableNode(
                name=var_name,
                type_suffix=type_suffix,
                subscripts=None,
                explicit_type_suffix=var_token.value[-1] in '$%!#',
                line_num=var_token.line,
                column=var_token.column
            )

            # Expect =
            self.expect(TokenType.EQUAL)

            # Parse start expression
            start_expr = self.parse_expression()
        else:
            raise ParseError("Expected variable after FOR", var_token)

        # Expect TO
        to_token = self.expect(TokenType.TO)

        # Parse end expression
        end_expr = self.parse_expression()

        # Optional STEP
        step_expr = None
        if self.match(TokenType.STEP):
            step_token = self.advance()
            step_expr = self.parse_expression()

        return ForStatementNode(
            variable=variable,
            start_expr=start_expr,
            end_expr=end_expr,
            step_expr=step_expr,
            line_num=token.line,
            column=token.column
        )

    def parse_next(self) -> NextStatementNode:
        """
        Parse NEXT statement

        Syntax: NEXT [variable [, variable ...]]
        """
        token = self.advance()

        variables: List[VariableNode] = []

        # Parse optional variable list
        while not self.at_end_of_statement():
            if self.match(TokenType.IDENTIFIER):
                var_token = self.advance()
                # Extract type suffix and strip from name
                var_name, type_suffix = self.split_name_and_suffix(var_token.value)

                # If no explicit suffix, check DEF type map
                if not type_suffix:
                    first_letter = var_name[0].lower()
                    if first_letter in self.def_type_map:
                        var_type = self.def_type_map[first_letter]
                        # Determine suffix based on DEF type
                        if var_type == TypeInfo.STRING:
                            type_suffix = '$'
                        elif var_type == TypeInfo.INTEGER:
                            type_suffix = '%'
                        elif var_type == TypeInfo.DOUBLE:
                            type_suffix = '#'
                        elif var_type == TypeInfo.SINGLE:
                            type_suffix = '!'

                variables.append(VariableNode(
                    name=var_name,
                    type_suffix=type_suffix,
                    subscripts=None,
                    explicit_type_suffix=var_token.value[-1] in '$%!#',
                    line_num=var_token.line,
                    column=var_token.column
                ))

                # Check for comma
                if self.match(TokenType.COMMA):
                    self.advance()
                else:
                    break
            else:
                break

        return NextStatementNode(
            variables=variables,
            line_num=token.line,
            column=token.column
        )

    def parse_while(self) -> WhileStatementNode:
        """
        Parse WHILE statement

        Syntax: WHILE condition
        """
        token = self.advance()

        # Parse condition
        condition = self.parse_expression()

        return WhileStatementNode(
            condition=condition,
            line_num=token.line,
            column=token.column
        )

    def parse_wend(self) -> WendStatementNode:
        """
        Parse WEND statement

        Syntax: WEND
        """
        token = self.advance()

        return WendStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_on(self) -> StatementNode:
        """
        Parse ON statement

        Syntax:
        - ON expression GOTO line1, line2, ...
        - ON expression GOSUB line1, line2, ...
        - ON ERROR GOTO line_number   (ON ERROR GOSUB is a Syntax error)
        """
        token = self.advance()

        # Check for ON ERROR
        if self.match(TokenType.ERROR):
            self.advance()

            # Only GOTO: MBASIC 5.21 has no ON ERROR GOSUB.  It is a Syntax
            # error, at run time for a stored line like any bad statement.
            if self.match(TokenType.GOTO):
                self.advance()
            else:
                raise ParseError("Expected GOTO after ON ERROR", self.current())
            is_gosub = False

            # Parse line number (0 means disable error handling)
            line_num_token = self.current()
            if line_num_token and line_num_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
                self.advance()
                return OnErrorStatementNode(
                    line_number=int(line_num_token.value),
                    is_gosub=is_gosub,
                    line_num=token.line,
                    column=token.column
                )
            else:
                raise ParseError("Expected line number after ON ERROR GOTO", line_num_token)

        # Parse expression
        expr = self.parse_expression()

        # Expect GOTO or GOSUB
        if self.match(TokenType.GOTO):
            self.advance()

            # Parse line number list
            line_numbers: List[int] = []
            while True:
                line_num_token = self.current()
                if line_num_token and line_num_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
                    self.advance()
                    line_numbers.append(int(line_num_token.value))
                else:
                    raise ParseError("Expected line number in ON GOTO list", line_num_token)

                if self.match(TokenType.COMMA):
                    self.advance()
                else:
                    break

            return OnGotoStatementNode(
                expression=expr,
                line_numbers=line_numbers,
                line_num=token.line,
                column=token.column
            )

        elif self.match(TokenType.GOSUB):
            self.advance()

            # Parse line number list
            line_numbers: List[int] = []
            while True:
                line_num_token = self.current()
                if line_num_token and line_num_token.type in (TokenType.NUMBER, TokenType.LINE_NUMBER):
                    self.advance()
                    line_numbers.append(int(line_num_token.value))
                else:
                    raise ParseError("Expected line number in ON GOSUB list", line_num_token)

                if self.match(TokenType.COMMA):
                    self.advance()
                else:
                    break

            return OnGosubStatementNode(
                expression=expr,
                line_numbers=line_numbers,
                line_num=token.line,
                column=token.column
            )

        else:
            raise ParseError(f"Expected GOTO or GOSUB after ON expression", self.current())

    def parse_dim(self) -> DimStatementNode:
        """
        Parse DIM statement

        Syntax: DIM array1(dims), array2(dims), ...

        Dimension expressions: This implementation accepts any expression for array dimensions
        (e.g., DIM A(X*2, Y+1)), with dimensions evaluated at runtime. This matches MBASIC 5.21
        behavior which evaluates dimension expressions at runtime (not compile-time).
        Note: Some compiled BASICs (e.g., QuickBASIC) may require constants only.
        """
        token = self.advance()

        arrays: List[ArrayDeclNode] = []

        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Parse array name
            name_token = self.expect(TokenType.IDENTIFIER)
            name = name_token.value
            bare = name[-1] not in '$%!#'

            # Determine type suffix based on explicit suffix or DEF type
            # If no explicit suffix, check DEF type map and add appropriate suffix
            if name and name[-1] not in '$%!#':
                # No explicit suffix - check DEF type map
                first_letter = name[0].lower()
                if first_letter in self.def_type_map:
                    var_type = self.def_type_map[first_letter]
                    # Append appropriate suffix based on DEF type
                    if var_type == TypeInfo.STRING:
                        name = name + '$'
                    elif var_type == TypeInfo.INTEGER:
                        name = name + '%'
                    elif var_type == TypeInfo.DOUBLE:
                        name = name + '#'
                    # SINGLE (!) is the default, no need to add suffix

            # Expect opening parenthesis
            self.expect(TokenType.LPAREN)

            # Parse dimensions
            dimensions: List[ExpressionNode] = []
            while not self.match(TokenType.RPAREN):
                dim_expr = self.parse_expression()
                dimensions.append(dim_expr)

                if self.match(TokenType.COMMA):
                    self.advance()
                elif not self.match(TokenType.RPAREN):
                    raise ParseError("Expected , or ) in DIM statement", self.current())

            self.expect(TokenType.RPAREN)

            arrays.append(ArrayDeclNode(
                name=name,
                dimensions=dimensions,
                line_num=name_token.line,
                column=name_token.column,
                bare=bare
            ))

            # Check for comma (more arrays)
            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        return DimStatementNode(
            arrays=arrays,
            line_num=token.line,
            column=token.column
        )

    def _apply_def_type(self, name: str) -> str:
        """Add the suffix a DEF statement gives a name that has none."""
        if not name or name[-1] in '$%!#':
            return name
        var_type = self.def_type_map.get(name[0].lower())
        if var_type == TypeInfo.STRING:
            return name + '$'
        if var_type == TypeInfo.INTEGER:
            return name + '%'
        if var_type == TypeInfo.DOUBLE:
            return name + '#'
        return name             # SINGLE is the default and carries no suffix

    def parse_erase(self) -> EraseStatementNode:
        """Parse ERASE statement

        Syntax:
            ERASE array1, array2, ...

        Examples:
            ERASE A, B$, C
            ERASE M : DIM M(64)   (two statements on one line, separated by colon)
        """
        token = self.advance()

        array_names: List[str] = []
        bare: List[bool] = []

        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Parse array name (just identifier, no subscripts). DIM resolves a
            # bare name against the DEF type map, and ERASE has to resolve it
            # the same way or the two disagree about which array is meant:
            # under DEFINT A-Z, DIM M(64) is m% and ERASE M was looking for m!,
            # so the ERASE/DIM idiom on one line silently erased nothing.
            name_token = self.expect(TokenType.IDENTIFIER)
            array_names.append(self._apply_def_type(name_token.value))
            bare.append(name_token.value[-1] not in '$%!#')

            # Check for comma (more arrays)
            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        return EraseStatementNode(
            array_names=array_names,
            line_num=token.line,
            column=token.column,
            bare=bare
        )

    def parse_mid_assignment(self) -> MidAssignmentStatementNode:
        """Parse MID$ assignment statement

        Syntax:
            MID$(string_var, start, length) = value

        Example:
            MID$(A$, 3, 5) = "HELLO"
            MID$(P$(I), J, 1) = " "

        Note: The lexer tokenizes 'MID$' from source as TokenType.MID. The token TYPE is
        named 'MID' (enum constant), but the token represents the full 'MID$' keyword with
        the dollar sign as an integral part (not a separate type suffix token).
        """
        token = self.current()  # MID token (TokenType.MID represents 'MID$' from source)
        self.advance()  # Skip MID token
        read = []       # the arguments read so far, for a statement that fails half way

        try:
            # Expect opening parenthesis
            self.expect(TokenType.LPAREN)

            # Parse string variable (can be array element)
            string_var = self.parse_expression()
            read.append(string_var)

            # Expect comma
            self.expect(TokenType.COMMA)

            # Parse start position
            start = self.parse_expression()
            read.append(start)

            # The length is optional: MID$(A$, 2) = X$ replaces up to the end
            length = None
            if self.match(TokenType.COMMA):
                self.advance()
                length = self.parse_expression()
                read.append(length)

            # Expect closing parenthesis
            self.expect(TokenType.RPAREN)

            # Expect equals sign
            self.expect(TokenType.EQUAL)
        except ParseError as e:
            # MID$(A$,0,2,3)="x" is Illegal function call, like the function
            self._note_partial_call(e, 'MID$', read)
            raise

        # Parse value expression
        value = self.parse_expression()

        return MidAssignmentStatementNode(
            string_var=string_var,
            start=start,
            length=length,
            value=value,
            line_num=token.line,
            column=token.column
        )

    def parse_deftype(self) -> DefTypeStatementNode:
        """Parse DEFINT/DEFSNG/DEFDBL/DEFSTR statement

        Design decision: This method updates def_type_map during PARSING, not during execution.
        This is necessary because:
        1. The type map must be available when parsing subsequent variable declarations
           (DIM, FOR, etc.) to infer their types
        2. In batch mode, DEFTYPE statements can appear anywhere and affect variables
           declared before or after them in the source
        3. The map must be consistent across all statements in a program

        The def_type_map is shared across all statements (both interactive and batch modes).
        The AST node is created for program serialization/documentation.
        """
        token = self.advance()
        var_type = TypeInfo.from_def_statement(token.type)

        letters: set = set()

        # Parse letter ranges
        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Get first letter (normalize to lowercase for def_type_map)
            letter_token = self.expect(TokenType.IDENTIFIER)
            first_letter_lower = letter_token.value[0].lower()

            # Check for range (A-Z)
            if self.match(TokenType.MINUS):
                self.advance()
                last_letter_token = self.expect(TokenType.IDENTIFIER)
                last_letter_lower = last_letter_token.value[0].lower()

                # Update def_type_map and letters set for range (use lowercase)
                for letter in range(ord(first_letter_lower), ord(last_letter_lower) + 1):
                    letter_char = chr(letter)
                    self.def_type_map[letter_char] = var_type
                    letters.add(letter_char)
            else:
                # Single letter
                # Update def_type_map and letters set for single letter (use lowercase)
                self.def_type_map[first_letter_lower] = var_type
                letters.add(first_letter_lower)

            # Check for comma (more letters)
            if self.match(TokenType.COMMA):
                self.advance()

        return DefTypeStatementNode(
            var_type=var_type,
            letters=letters,
            line_num=token.line,
            column=token.column
        )

    def parse_deffn(self) -> DefFnStatementNode:
        """
        Parse DEF FN statement - user-defined function

        Syntax: DEF FNname[(param1, param2, ...)] = expression
        Note: FN is part of the function name, e.g., "FNR", "FNA$"

        Function name normalization: All function names are normalized to lowercase with
        'fn' prefix (e.g., "FNR" becomes "fnr", "FNA$" becomes "fna") for consistent
        lookup. Type suffixes are stripped from the name during normalization. This matches
        the lexer's identifier normalization and ensures function calls match their
        definitions regardless of case or type suffix.

        Key points:
        - Type suffix characters ($, %, !, #) are STRIPPED during normalization
        - Only the 'fn' + base name is kept for function lookup
        - "DEF FNA$" and "DEF FNA" define the SAME function (both become "fna")

        Examples:
            DEF FNR(X) = INT(X*100+.5)/100        -> function name "fnr"
            DEF FNA$(U,V) = P1$+CHR$(31+U*2)...   -> function name "fna" ($ stripped)
            DEF FNB = 42  (no parameters)          -> function name "fnb"
        """
        token = self.advance()  # Consume DEF

        # DEF USR[n] = address
        usr_token = self.current()
        if usr_token and usr_token.type == TokenType.USR:
            self.advance()
            index = self._parse_usr_digit()
            self.expect(TokenType.EQUAL)
            address = self.parse_expression()
            return DefUsrStatementNode(
                index=index,
                address=address,
                line_num=token.line,
                column=token.column
            )

        # Next token should be identifier starting with "FN"
        # In MBASIC, "DEF FNR(X)" means function name is "FNR"
        fn_name_token = self.current()

        if fn_name_token and fn_name_token.type == TokenType.FN:
            # Handle "DEF FN name" with space (FN is separate token)
            # Lexer tokenizes "DEF FN R" as: DEF token, FN token, IDENTIFIER "r"
            self.advance()
            fn_name_token = self.expect(TokenType.IDENTIFIER)
            raw_name = fn_name_token.value
            # Strip type suffix from the name (e.g., "test$" -> "test")
            type_suffix = self.get_type_suffix(raw_name)
            if type_suffix:
                raw_name = raw_name[:-1]
            function_name = "fn" + raw_name  # Add 'fn' prefix to match function calls
            fn_suffix = type_suffix
        elif fn_name_token and fn_name_token.type == TokenType.IDENTIFIER:
            # Handle "DEF FNR" without space (FN and name are single identifier token)
            # Lexer tokenizes "DEF FNR" as: DEF token, IDENTIFIER "fnr"
            # The lexer already normalized to lowercase and kept 'fn' as part of identifier
            if not fn_name_token.value.startswith("fn"):
                raise ParseError("DEF function name must start with FN", fn_name_token)
            self.advance()
            raw_name = fn_name_token.value
            # Strip type suffix from the name (e.g., "fntest$" -> "fntest")
            type_suffix = self.get_type_suffix(raw_name)
            if type_suffix:
                raw_name = raw_name[:-1]
            function_name = raw_name  # Already has 'fn' prefix from lexer
            fn_suffix = type_suffix
        else:
            raise ParseError("Expected function name after DEF", fn_name_token)

        # Parse parameters (optional)
        parameters = []
        if self.match(TokenType.LPAREN):
            self.advance()

            # Parse parameter list
            if not self.match(TokenType.RPAREN):
                while True:
                    param_token = self.expect(TokenType.IDENTIFIER)
                    # Split parameter name and type suffix (e.g., "z$" -> name="z", suffix="$")
                    param_name = param_token.value
                    param_type_suffix = self.get_type_suffix(param_name)
                    param_explicit = bool(param_type_suffix)
                    if param_type_suffix:
                        param_name = param_name[:-1]  # Remove suffix from name
                    else:
                        # A DEFtype letter types the parameter, as it does the body's uses
                        param_type_suffix = self.split_name_and_suffix(param_name)[1]
                    # Create VariableNode for each parameter
                    param_var = VariableNode(
                        name=param_name,
                        type_suffix=param_type_suffix,
                        subscripts=None,
                        explicit_type_suffix=param_explicit,
                        line_num=param_token.line,
                        column=param_token.column
                    )
                    parameters.append(param_var)

                    if self.match(TokenType.COMMA):
                        self.advance()
                    else:
                        break

            self.expect(TokenType.RPAREN)

        # Expect = sign
        self.expect(TokenType.EQUAL)

        # Parse function body expression
        expression = self.parse_expression()

        explicit_fn_suffix = bool(fn_suffix)
        if not fn_suffix:
            # The binary types an unsuffixed function by the letter after FN
            fn_suffix = self.split_name_and_suffix(function_name[2:])[1]

        return DefFnStatementNode(
            name=function_name,
            parameters=parameters,
            expression=expression,
            line_num=token.line,
            column=token.column,
            type_suffix=fn_suffix,
            explicit_type_suffix=explicit_fn_suffix
        )

    def parse_common(self) -> CommonStatementNode:
        """Parse COMMON statement

        Syntax:
            COMMON variable1, variable2, array1(), string$, ...

        The empty parentheses () indicate an array variable (all elements shared).
        Keep the array marker so a scalar and an array can have the same name.

        Examples:
            COMMON A, B, C           - Simple variables
            COMMON X, Y(), NAME$     - Mix of simple var, array, and string
        """
        after_colon = self.position > 0 and self.peek(-1).type == TokenType.COLON
        token = self.advance()

        variables = []

        # Parse comma-separated list of variables
        while True:
            var_token = self.current()
            if not var_token or var_token.type != TokenType.IDENTIFIER:
                raise ParseError("Expected variable name in COMMON", var_token)

            var_name = var_token.value
            self.advance()

            # Check for array indicator ()
            # We consume the parentheses but don't need to store array dimension info
            # (COMMON shares the entire array, not specific subscripts)
            if self.match(TokenType.LPAREN):
                self.advance()
                if not self.match(TokenType.RPAREN):
                    raise ParseError("COMMON arrays must use empty parentheses () - subscripts not allowed", self.current())
                self.advance()
                var_name += '()'

            variables.append(var_name)

            # Check for more variables
            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        return CommonStatementNode(
            after_colon=after_colon,
            variables=variables,
            line_num=token.line,
            column=token.column
        )

    @staticmethod
    def _open_mode(expr):
        """The mode of a classic OPEN: (letter, None) for a string literal,
        ("", expr) for any other expression. The letter of an empty literal is
        "" (Bad file mode when the statement runs)."""
        if isinstance(expr, StringNode):
            return (expr.value[:1].upper(), None)
        return ("", expr)

    def parse_open(self) -> OpenStatementNode:
        """
        Parse OPEN statement

        Syntax variations:
        - OPEN "R", #1, "FILENAME"
        - OPEN "I", #1, "FILENAME"
        - OPEN "O", #1, "FILENAME"
        - OPEN "R", #1, "FILENAME", record_length
        - OPEN filename$ FOR INPUT AS #1
        - OPEN filename$ FOR OUTPUT AS #1
        - OPEN filename$ FOR APPEND AS #1
        """
        token = self.advance()

        # Check for modern syntax: OPEN filename$ FOR mode AS #n
        # vs classic syntax: OPEN mode, #n, filename$

        # Look ahead to determine syntax
        if self.match(TokenType.STRING):
            # Could be either: OPEN "mode" or OPEN "filename" FOR
            # Parse as expression and decide based on what follows
            first_arg = self.parse_expression()

            if self.match(TokenType.FOR):
                # Modern syntax: OPEN filename$ FOR mode AS #n
                self.advance()

                # Parse mode (INPUT/OUTPUT/APPEND)
                mode_token = self.current()
                if mode_token and mode_token.type in (TokenType.INPUT, TokenType.OUTPUT):
                    mode = mode_token.type.name[0]  # "I" or "O"
                    self.advance()
                elif mode_token and mode_token.type == TokenType.IDENTIFIER and mode_token.value.upper() == "APPEND":
                    mode = "A"
                    self.advance()
                else:
                    raise ParseError("Expected INPUT, OUTPUT, or APPEND after FOR", mode_token)

                # Expect AS
                if self.match(TokenType.AS):
                    self.advance()

                # Expect # and file number
                if self.match(TokenType.HASH):
                    self.advance()

                file_number = self.parse_expression()

                return OpenStatementNode(
                    mode=mode,
                    file_number=file_number,
                    filename=first_arg,
                    record_length=None,
                    line_num=token.line,
                    column=token.column
                )
            else:
                # Classic syntax: OPEN "mode", #n, filename$
                # First arg is the mode string: a literal gives the letter here,
                # any other expression is evaluated when the statement runs
                mode, mode_expr = self._open_mode(first_arg)

                # Expect comma
                self.expect(TokenType.COMMA)

                # Expect # and file number
                if self.match(TokenType.HASH):
                    self.advance()

                file_number = self.parse_expression()

                # Expect comma
                self.expect(TokenType.COMMA)

                # Parse filename
                filename = self.parse_expression()

                # Optional record length
                record_length = None
                if self.match(TokenType.COMMA):
                    self.advance()
                    record_length = self.parse_expression()

                return OpenStatementNode(
                    mode=mode,
                    mode_expr=mode_expr,
                    file_number=file_number,
                    filename=filename,
                    record_length=record_length,
                    line_num=token.line,
                    column=token.column
                )
        else:
            # Parse mode expression
            mode_expr = self.parse_expression()

            # A literal gives the mode letter here, any other expression
            # (a number, M$) is evaluated when the statement runs
            mode, mode_expr = self._open_mode(mode_expr)

            # Expect comma
            self.expect(TokenType.COMMA)

            # Expect # and file number
            if self.match(TokenType.HASH):
                self.advance()

            file_number = self.parse_expression()

            # Expect comma
            self.expect(TokenType.COMMA)

            # Parse filename
            filename = self.parse_expression()

            # Optional record length
            record_length = None
            if self.match(TokenType.COMMA):
                self.advance()
                record_length = self.parse_expression()

            return OpenStatementNode(
                mode=mode,
                mode_expr=mode_expr,
                file_number=file_number,
                filename=filename,
                record_length=record_length,
                line_num=token.line,
                column=token.column
            )

    def parse_close(self) -> CloseStatementNode:
        """
        Parse CLOSE statement

        Syntax: CLOSE [#]n [, [#]n ...]
        """
        token = self.advance()

        file_numbers: List[ExpressionNode] = []

        # CLOSE can be called without arguments to close all files
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            while True:
                # Optional # before file number
                if self.match(TokenType.HASH):
                    self.advance()

                file_number = self.parse_expression()
                file_numbers.append(file_number)

                if self.match(TokenType.COMMA):
                    self.advance()
                else:
                    break

        return CloseStatementNode(
            file_numbers=file_numbers,
            line_num=token.line,
            column=token.column
        )

    def parse_reset(self) -> ResetStatementNode:
        """
        Parse RESET statement

        Syntax: RESET

        RESET closes all open files. No parameters.
        """
        token = self.advance()

        return ResetStatementNode(
            line_num=token.line,
            column=token.column
        )

    def parse_kill(self) -> KillStatementNode:
        """Parse KILL statement

        Syntax:
            KILL filename$
        """
        token = self.advance()

        # Parse filename expression (must be string)
        filename = self.parse_expression()

        return KillStatementNode(
            filename=filename,
            line_num=token.line,
            column=token.column
        )

    def parse_name(self) -> NameStatementNode:
        """Parse NAME statement

        Syntax:
            NAME oldfile$ AS newfile$
        """
        token = self.advance()

        # Parse old filename expression (must be string)
        old_filename = self.parse_expression()

        # Expect AS keyword
        self.expect(TokenType.AS)

        # Parse new filename expression (must be string)
        new_filename = self.parse_expression()

        return NameStatementNode(
            old_filename=old_filename,
            new_filename=new_filename,
            line_num=token.line,
            column=token.column
        )

    def parse_lset(self) -> LsetStatementNode:
        """Parse LSET statement

        Syntax:
            LSET field_var = string_expr
        """
        token = self.advance()

        # Parse variable
        var = self.parse_variable_or_function()
        if not isinstance(var, VariableNode):
            raise ParseError("Expected variable in LSET statement", token)

        # Expect =
        self.expect(TokenType.EQUAL)

        # Parse expression
        expr = self.parse_expression()

        return LsetStatementNode(
            variable=var,
            expression=expr,
            line_num=token.line,
            column=token.column
        )

    def parse_rset(self) -> RsetStatementNode:
        """Parse RSET statement

        Syntax:
            RSET field_var = string_expr
        """
        token = self.advance()

        # Parse variable
        var = self.parse_variable_or_function()
        if not isinstance(var, VariableNode):
            raise ParseError("Expected variable in RSET statement", token)

        # Expect =
        self.expect(TokenType.EQUAL)

        # Parse expression
        expr = self.parse_expression()

        return RsetStatementNode(
            variable=var,
            expression=expr,
            line_num=token.line,
            column=token.column
        )

    def parse_field(self) -> FieldStatementNode:
        """
        Parse FIELD statement

        Syntax: FIELD #n, width AS variable$ [, width AS variable$ ...]
        """
        token = self.advance()

        # Expect # and file number
        if self.match(TokenType.HASH):
            self.advance()

        file_number = self.parse_expression()

        # Expect comma
        self.expect(TokenType.COMMA)

        # Parse field definitions
        fields: List[tuple] = []

        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Parse width
            width = self.parse_expression()

            # Expect AS
            self.expect(TokenType.AS)

            # Parse variable (may have subscripts for array elements)
            variable = self.parse_variable_or_function()
            if not isinstance(variable, VariableNode):
                raise ParseError("Expected variable after AS in FIELD statement", self.current())

            fields.append((width, variable))

            # Check for more fields
            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        # A token left over (NAME$: the reserved word NAME, then '$') makes the whole FIELD a Syntax error
        if not self.at_end_of_line() and not self.match(TokenType.COLON, TokenType.ELSE):
            raise ParseError("Unexpected token in FIELD statement", self.current())

        return FieldStatementNode(
            file_number=file_number,
            fields=fields,
            line_num=token.line,
            column=token.column
        )

    def parse_get(self) -> GetStatementNode:
        """
        Parse GET statement

        Syntax: GET #n [, record_number]
        """
        token = self.advance()

        # Expect # and file number
        if self.match(TokenType.HASH):
            self.advance()

        file_number = self.parse_expression()

        # Optional record number
        record_number = None
        if self.match(TokenType.COMMA):
            self.advance()
            record_number = self.parse_expression()

        return GetStatementNode(
            file_number=file_number,
            record_number=record_number,
            line_num=token.line,
            column=token.column
        )

    def parse_put(self) -> PutStatementNode:
        """
        Parse PUT statement

        Syntax: PUT #n [, record_number]
        """
        token = self.advance()

        # Expect # and file number
        if self.match(TokenType.HASH):
            self.advance()

        file_number = self.parse_expression()

        # Optional record number
        record_number = None
        if self.match(TokenType.COMMA):
            self.advance()
            record_number = self.parse_expression()

        return PutStatementNode(
            file_number=file_number,
            record_number=record_number,
            line_num=token.line,
            column=token.column
        )

    def parse_line_input(self) -> LineInputStatementNode:
        """
        Parse LINE INPUT statement

        Syntax:
        - LINE INPUT variable$
        - LINE INPUT "prompt"; variable$
        - LINE INPUT #n, variable$

        LINE INPUT reads an entire line including commas (unlike INPUT which treats
        commas as field separators).
        """
        token = self.advance()

        # Handle tokenization quirk: lexer may produce separate INPUT token after LINE
        if self.match(TokenType.INPUT):
            self.advance()

        file_number = None
        prompt = None
        keep_cursor = False

        # Check for # (file input)
        if self.match(TokenType.HASH):
            self.advance()
            file_number = self.parse_expression()
            self.expect(TokenType.COMMA)
        else:
            # LINE INPUT; "prompt"; var$ - the semicolon only keeps the cursor on the line
            if self.match(TokenType.SEMICOLON):
                self.advance()
                keep_cursor = True
            # Check for optional prompt string
            if self.match(TokenType.STRING):
                prompt = StringNode(
                    value=self.advance().value,
                    line_num=token.line,
                    column=token.column
                )
                # Expect semicolon or comma after prompt
                if self.match(TokenType.SEMICOLON, TokenType.COMMA):
                    self.advance()

        # Parse variable
        var_token = self.expect(TokenType.IDENTIFIER)
        # Extract type suffix and strip from name
        var_name, type_suffix = self.split_name_and_suffix(var_token.value)

        # Optional array subscripts: LINE INPUT A$(I,J)
        subscripts = None
        if self.match(TokenType.LPAREN):
            self.advance()
            subscripts = [self.parse_expression()]
            while self.match(TokenType.COMMA):
                self.advance()
                subscripts.append(self.parse_expression())
            self.expect(TokenType.RPAREN)

        variable = VariableNode(
            name=var_name,
            type_suffix=type_suffix,
            subscripts=subscripts,
            original_case=(getattr(var_token, 'original_case', None) or var_token.value)[:len(var_name)],
            explicit_type_suffix=var_token.value[-1] in '$%!#',
            line_num=var_token.line,
            column=var_token.column
        )

        return LineInputStatementNode(
            keep_cursor=keep_cursor,
            file_number=file_number,
            prompt=prompt,
            variable=variable,
            line_num=token.line,
            column=token.column
        )

    def parse_write(self) -> WriteStatementNode:
        """
        Parse WRITE statement

        Syntax:
        - WRITE expr1, expr2, ...
        - WRITE #n, expr1, expr2, ...
        """
        token = self.advance()

        file_number = None
        file_comma = True

        # Check for # (file output)
        if self.match(TokenType.HASH):
            self.advance()
            file_number = self.parse_expression()

            if self.match(TokenType.COMMA):
                self.advance()
            else:
                file_comma = False

        # Parse items and separators. MBASIC accepts a line with a leading or
        # doubled separator and fails when it runs, so the whole run of items
        # and separators is kept in `sequence` for LIST.
        expressions: List[ExpressionNode] = []
        sequence: List[Any] = []
        trailing_separator = None
        irregular = False
        expect_item = True

        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            if self.match(TokenType.COMMA, TokenType.SEMICOLON):
                separator = self.advance()
                sep = ',' if separator.type == TokenType.COMMA else ';'
                sequence.append(sep)
                if expect_item:
                    irregular = True
                else:
                    expect_item = True
                    if self.at_end_of_line() or self.match(TokenType.COLON):
                        # WRITE 1; is accepted; the error comes when it runs
                        trailing_separator = sep
                        break
            elif expect_item:
                expr = self.parse_expression()
                sequence.append(expr)
                if not irregular:
                    expressions.append(expr)
                expect_item = False
            else:
                break

        return WriteStatementNode(
            file_number=file_number,
            expressions=expressions,
            line_num=token.line,
            column=token.column,
            trailing_separator=None if irregular else trailing_separator,
            file_comma=file_comma,
            bad_separator=irregular,
            sequence=sequence if irregular else None
        )

    def parse_read(self) -> ReadStatementNode:
        """
        Parse READ statement

        Syntax: READ var1, var2, var3(subscript), ...

        Variables can be simple or array elements
        """
        token = self.advance()

        variables: List[VariableNode] = []
        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            var_token = self.expect(TokenType.IDENTIFIER)

            # Check for array subscripts
            subscripts = None
            if self.match(TokenType.LPAREN):
                self.advance()
                subscripts = []

                # Parse subscript expressions
                while not self.match(TokenType.RPAREN):
                    subscripts.append(self.parse_expression())

                    if self.match(TokenType.COMMA):
                        self.advance()
                    elif not self.match(TokenType.RPAREN):
                        raise ParseError("Expected , or ) in array subscript", self.current())

                self.expect(TokenType.RPAREN)

            # Extract type suffix and strip from name
            var_name, type_suffix = self.split_name_and_suffix(var_token.value)

            # If no explicit suffix, check DEF type map
            if not type_suffix:
                first_letter = var_name[0].lower()
                if first_letter in self.def_type_map:
                    var_type = self.def_type_map[first_letter]
                    # Determine suffix based on DEF type
                    if var_type == TypeInfo.STRING:
                        type_suffix = '$'
                    elif var_type == TypeInfo.INTEGER:
                        type_suffix = '%'
                    elif var_type == TypeInfo.DOUBLE:
                        type_suffix = '#'
                    elif var_type == TypeInfo.SINGLE:
                        type_suffix = '!'

            variables.append(VariableNode(
                name=var_name,
                type_suffix=type_suffix,
                subscripts=subscripts,
                explicit_type_suffix=var_token.value[-1] in '$%!#',
                line_num=var_token.line,
                column=var_token.column
            ))

            if self.match(TokenType.COMMA):
                self.advance()
            else:
                break

        return ReadStatementNode(
            variables=variables,
            line_num=token.line,
            column=token.column
        )

    def parse_data(self) -> DataStatementNode:
        """Parse DATA statement - Syntax: DATA value1, value2, ...

        DATA items can be:
        - Numbers: DATA 1, 2, 3
        - Quoted strings: DATA "HELLO", "WORLD"
        - Unquoted strings: DATA HELLO WORLD, FOO BAR

        Unquoted strings extend until comma, colon, end of line, or unrecognized token.
        Line numbers (e.g., DATA 100 200): These are tokenized as LINE_NUMBER tokens
        but are converted to strings and included in unquoted string values.
        """
        after_colon = self.position > 0 and self.peek(-1).type == TokenType.COLON
        token = self.advance()

        values: List[ExpressionNode] = []
        while not self.at_end_of_line() and not self.match(TokenType.COLON):
            # Try to parse as expression (handles numbers and quoted strings)
            # If that fails or we encounter identifiers, treat as unquoted string

            if self.at_end_of_tokens():
                break
            current_token = self.current()

            # If it's a string literal, number, or signed number, parse as expression
            if current_token.type == TokenType.STRING and current_token.raw_data:
                self.advance()
                values.append(StringNode(value=current_token.value, line_num=current_token.line,
                                         column=current_token.column, raw=True))
            elif current_token.type == TokenType.STRING and current_token.bad_tail:
                self.advance()
                values.append(StringNode(value=current_token.value, line_num=current_token.line,
                                         column=current_token.column, bad_tail=True))
            elif current_token.type in (TokenType.STRING, TokenType.NUMBER):
                value = self.parse_expression()
                values.append(value)
            elif current_token.type in (TokenType.MINUS, TokenType.PLUS):
                # Could be a signed number - parse as expression
                value = self.parse_expression()
                values.append(value)
            else:
                # Unquoted string - collect identifiers/keywords until comma or end
                string_parts = []
                while not self.at_end_of_line() and not self.match(TokenType.COLON) and not self.match(TokenType.COMMA):
                    tok = self.current()
                    if tok is None:
                        break

                    # Accept identifiers, numbers (as text), and keywords as part of unquoted strings
                    if tok.type == TokenType.IDENTIFIER:
                        string_parts.append(tok.value)
                        self.advance()
                    elif tok.type == TokenType.NUMBER:
                        string_parts.append(str(tok.value))
                        self.advance()
                    elif tok.type == TokenType.LINE_NUMBER:
                        string_parts.append(str(tok.value))
                        self.advance()
                    elif tok.type in (TokenType.MINUS, TokenType.PLUS):
                        # Allow +/- in unquoted strings (for things like "E-5")
                        string_parts.append(tok.value if hasattr(tok, 'value') else tok.type.name)
                        self.advance()
                    elif tok.value is not None and isinstance(tok.value, str):
                        # Any keyword with a string value - treat as part of unquoted string
                        # This handles keywords like TO, FOR, IF, etc. in DATA statements
                        string_parts.append(tok.value)
                        self.advance()
                    else:
                        # Unknown token type without string value - stop here
                        break

                # Join the parts with spaces to form the unquoted string
                unquoted_str = ' '.join(string_parts).strip()
                if unquoted_str:
                    values.append(StringNode(
                        value=unquoted_str,
                        line_num=token.line,
                        column=token.column
                    ))

            # Check for comma separator
            if self.match(TokenType.COMMA):
                self.advance()
            elif not self.at_end_of_line() and not self.match(TokenType.COLON):
                # No comma but more tokens - this shouldn't happen if parsing is correct
                break

        if not values:
            # DATA with nothing after it is one empty item (measured: READ A$ gives "",
            # READ A gives 0), not a statement READ passes over
            values.append(StringNode(value="", line_num=token.line, column=token.column, raw=True))

        return DataStatementNode(
            values=values,
            after_colon=after_colon,
            line_num=token.line,
            column=token.column
        )

    def parse_restore(self) -> RestoreStatementNode:
        """Parse RESTORE statement - Syntax: RESTORE [line_number]"""
        token = self.advance()

        line_number = None
        if self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
            line_number = int(self.advance().value)

        return RestoreStatementNode(
            line_number=line_number,
            line_num=token.line,
            column=token.column
        )

    def parse_swap(self) -> SwapStatementNode:
        """Parse SWAP statement - Syntax: SWAP var1, var2

        Variables can be simple variables or array elements with subscripts.
        """
        token = self.advance()

        # Parse first variable (may have subscripts)
        var1 = self.parse_variable_or_function()
        if not isinstance(var1, VariableNode):
            raise ParseError("Expected variable in SWAP statement", token)

        self.expect(TokenType.COMMA)

        # Parse second variable (may have subscripts)
        var2 = self.parse_variable_or_function()
        if not isinstance(var2, VariableNode):
            raise ParseError("Expected variable in SWAP statement", self.current())

        return SwapStatementNode(
            var1=var1,
            var2=var2,
            line_num=token.line,
            column=token.column
        )

    def parse_clear(self) -> ClearStatementNode:
        """Parse CLEAR statement - Syntax: CLEAR [n] [,[memory_top] [,stack_space]]"""
        token = self.advance()

        string_space = None
        memory_top = None
        stack_space = None

        # CLEAR can have optional arguments: [n] [,[memory_top] [,stack_space]]
        if not self.at_end_of_line() and not self.match(TokenType.COLON, TokenType.ELSE):
            if not self.match(TokenType.COMMA):
                string_space = self.parse_expression()

            if self.match(TokenType.COMMA):
                self.advance()
                if not (self.at_end_of_line() or self.match(TokenType.COLON, TokenType.ELSE, TokenType.COMMA)):
                    memory_top = self.parse_expression()
                if self.match(TokenType.COMMA):
                    self.advance()
                    if not self.at_end_of_line() and not self.match(TokenType.COLON, TokenType.ELSE):
                        stack_space = self.parse_expression()
                if self.match(TokenType.COMMA):
                    # A fourth argument is a Syntax error found before any
                    # argument runs (CLEAR 1,2,3,4 gives only error 2).
                    raise ParseError("CLEAR takes at most three arguments", self.current())

        return ClearStatementNode(
            string_space=string_space,
            memory_top=memory_top,
            stack_space=stack_space,
            line_num=token.line,
            column=token.column
        )

    def parse_option(self) -> OptionBaseStatementNode:
        """Parse OPTION BASE statement

        Syntax: OPTION BASE 0 | 1

        Sets the lower bound for array indices. Default is 0.
        Must appear before any DIM statements.
        """
        token = self.advance()  # Consume OPTION

        # Expect BASE keyword
        if not self.match(TokenType.BASE):
            raise ParseError("Expected BASE after OPTION", self.current())
        self.advance()  # Consume BASE

        # Expect 0 or 1
        base_token = self.current()
        if base_token.type != TokenType.NUMBER:
            raise ParseError("Expected 0 or 1 after OPTION BASE", base_token)

        base_value = int(base_token.value)
        if base_value not in (0, 1):
            raise ParseError("OPTION BASE must be 0 or 1", base_token)

        self.advance()  # Consume number

        return OptionBaseStatementNode(
            base=base_value,
            line_num=token.line,
            column=token.column
        )

    def parse_null(self) -> NullStatementNode:
        """Parse NULL statement: NULL count (a ',' after the count is a Syntax error)"""
        token = self.advance()
        return NullStatementNode(count=self.parse_expression(),
                                 line_num=token.line, column=token.column)

    def parse_width(self) -> WidthStatementNode:
        """Parse WIDTH statement.

        Syntax: WIDTH width  or  WIDTH LPRINT width

        The parsed statement contains:
        - width: Column width expression (typically 40 or 80)
        - bad_device: a ',' follows the width, which MBASIC 5.21 runs as "set
          the width, then Syntax error".  device is what followed the ','.
        """
        token = self.advance()

        if self.match(TokenType.LPRINT):
            self.advance()
            return WidthStatementNode(
                width=self.parse_expression(),
                device=None,
                line_num=token.line,
                column=token.column,
                lprint=True
            )

        width = self.parse_expression()

        # WIDTH 40,1 sets the width, then fails with Syntax error (measured on
        # 5.21). What follows the ',' is never read, so it is not parsed for
        # errors; it is kept only so the line can be listed again.
        device = None
        bad_device = False
        if self.match(TokenType.COMMA):
            bad_device = True
            self.advance()
            if not self.at_end_of_line() and not self.match(TokenType.COLON, TokenType.ELSE):
                try:
                    device = self.parse_expression()
                except ParseError:
                    pass
            # Outside an IF, or in an ELSE clause, the failing WIDTH takes the
            # rest of the line, ELSE included (measured on 5.21).  In a THEN
            # clause the ELSE belongs to the IF.  The error ends the WIDTH
            # statement only, so a ':' statement behind it still runs after
            # RESUME NEXT (see execute_clause_statements).
            in_if = (getattr(self, '_if_depth', 0) > 0
                     and not getattr(self, '_in_else', False))
            while not self.at_end_of_line() and not self.match(TokenType.COLON):
                if in_if and self.match(TokenType.ELSE):
                    break
                self.position += 1

        return WidthStatementNode(
            width=width,
            device=device,
            line_num=token.line,
            column=token.column,
            bad_device=bad_device
        )

    def parse_poke(self) -> PokeStatementNode:
        """Parse POKE statement - Syntax: POKE address, value"""
        token = self.advance()

        address = self.parse_expression()
        self.expect(TokenType.COMMA)
        value = self.parse_expression()

        return PokeStatementNode(
            address=address,
            value=value,
            line_num=token.line,
            column=token.column
        )

    def parse_out(self) -> OutStatementNode:
        """Parse OUT statement - Syntax: OUT port, value"""
        token = self.advance()

        port = self.parse_expression()
        self.expect(TokenType.COMMA)
        value = self.parse_expression()

        return OutStatementNode(
            port=port,
            value=value,
            line_num=token.line,
            column=token.column
        )

    def parse_wait(self) -> WaitStatementNode:
        """Parse WAIT statement - Syntax: WAIT port, mask [, select]"""
        token = self.advance()

        port = self.parse_expression()
        self.expect(TokenType.COMMA)
        mask = self.parse_expression()

        select = None
        if self.match(TokenType.COMMA):
            self.advance()
            select = self.parse_expression()

        return WaitStatementNode(
            port=port,
            mask=mask,
            select=select,
            line_num=token.line,
            column=token.column
        )

    def parse_call(self) -> CallStatementNode:
        """
        Parse CALL statement - call machine language routine

        MBASIC 5.21 syntax:
            CALL address           - Call machine code at numeric address

        Extended syntax (for compatibility with other BASIC dialects):
            CALL ROUTINE(X,Y)      - Call with arguments

        Note: MBASIC 5.21 primarily uses the simple numeric address form. This parser
        also accepts the extended syntax (CALL routine_name(args)) for compatibility
        with code from other BASIC dialects, though this form is not validated against
        the MBASIC 5.21 specification.

        Examples:
            CALL 16384             - Call decimal address
            CALL &HC000            - Call hex address
            CALL A                 - Call address in variable
            CALL DIO+1             - Call computed address
            CALL MYSUB(X,Y)        - Call with arguments (extended syntax)
        """
        token = self.advance()

        # Parse the target (can be address or identifier)
        target = self.parse_expression()

        # Check if there are arguments
        # Note: CALL ROUTINE(X,Y) is parsed as VariableNode with subscripts
        arguments = []
        if isinstance(target, VariableNode) and target.subscripts:
            # Target was parsed as array access, but it's actually a call with args
            arguments = target.subscripts
            # Create a new variable node without subscripts for the target
            target = VariableNode(
                name=target.name,
                type_suffix=target.type_suffix,
                subscripts=None,
                explicit_type_suffix=target.explicit_type_suffix,
                line_num=target.line_num,
                column=target.column
            )
        elif isinstance(target, FunctionCallNode):
            # Target was parsed as function call with arguments
            arguments = target.arguments
            # Create a variable node for the subroutine name
            target = VariableNode(
                name=target.name,
                type_suffix=None,
                subscripts=None,
                explicit_type_suffix=True,      # a routine name: no DEFtype
                line_num=token.line,
                column=token.column
            )

        return CallStatementNode(
            target=target,
            arguments=arguments,
            line_num=token.line,
            column=token.column
        )

    def parse_error(self) -> ErrorStatementNode:
        """Parse ERROR statement

        Syntax: ERROR error_code

        Simulates an error with the specified error code.
        Sets ERR to error_code and ERL to current line number.
        """
        token = self.advance()  # Consume ERROR

        # Parse error code expression
        error_code = self.parse_expression()

        return ErrorStatementNode(
            error_code=error_code,
            line_num=token.line,
            column=token.column
        )

    def parse_resume(self) -> ResumeStatementNode:
        """Parse RESUME statement - Syntax: RESUME [NEXT | 0 | line_number]

        Note: RESUME with no argument retries the statement that caused the error.
        RESUME 0 also retries the error statement (same as RESUME with no argument).
        RESUME NEXT continues at the statement after the error.
        RESUME line_number continues at the specified line.

        AST representation:
        - RESUME (no arg) → line_number=None
        - RESUME 0 → line_number=0 (interpreter handles 0 same as None)
        - RESUME NEXT → line_number=-1 (sentinel value)
        - RESUME 100 → line_number=100
        """
        token = self.advance()

        line_number = None
        if self.match(TokenType.NEXT):
            self.advance()
            line_number = -1  # -1 sentinel means RESUME NEXT
        elif self.match(TokenType.LINE_NUMBER, TokenType.NUMBER):
            # Store the actual value (0 or other line number) in the AST
            # The interpreter handles line_number=0 the same as line_number=None
            line_number = int(self.advance().value)

        return ResumeStatementNode(
            line_number=line_number,
            line_num=token.line,
            column=token.column
        )

    def parse_set_setting(self) -> SetSettingStatementNode:
        """Parse SET statement for settings

        Syntax:
            SET "setting.name" value
            SET "setting.name" = value

        Examples:
            SET "case_conflict" "first_wins"
            SET "auto_number" 1
            SET "ui.font_size" 14

        Note: Setting names must be string literals to support dots.
        """
        token = self.advance()  # Consume SET

        # Parse setting name as string literal (to support dots in names)
        if not self.match(TokenType.STRING):
            raise ParseError(f"Expected setting name (string) after SET", self.current_token())

        setting_name = self.advance().value

        # Optional equals sign
        if self.match(TokenType.EQUAL):
            self.advance()

        # Parse value expression
        if self.at_end_of_line():
            raise ParseError(f"Expected value after SET {setting_name}", self.current_token())

        value = self.parse_expression()

        return SetSettingStatementNode(
            setting_name=setting_name,
            value=value,
            line_num=token.line,
            column=token.column
        )

    def parse_show_settings(self) -> ShowSettingsStatementNode:
        """Parse SHOW SETTINGS statement

        Syntax:
            SHOW SETTINGS              - Show all settings
            SHOW SETTINGS "pattern"    - Show settings matching pattern

        Examples:
            SHOW SETTINGS
            SHOW SETTINGS "variables"
            SHOW SETTINGS "editor.auto"

        Note: Pattern must be string literal to support dots.
        """
        token = self.advance()  # Consume SHOW
        self.expect(TokenType.SETTINGS)  # Consume SETTINGS

        # Optional pattern (string literal)
        pattern = None
        if not self.at_end_of_line() and not self.match(TokenType.COLON):
            if self.match(TokenType.STRING):
                pattern = self.advance().value

        return ShowSettingsStatementNode(
            pattern=pattern,
            line_num=token.line,
            column=token.column
        )

    def parse_help_setting(self) -> HelpSettingStatementNode:
        """Parse HELP SET statement

        Syntax:
            HELP SET "setting.name"

        Examples:
            HELP SET "case_conflict"
            HELP SET "auto_number"

        Note: Setting name must be string literal to support dots.
        """
        token = self.advance()  # Consume HELP
        self.expect(TokenType.SET)  # Consume SET

        # Parse setting name as string literal
        if not self.match(TokenType.STRING):
            raise ParseError(f"Expected setting name (string) after HELP SET", self.current_token())

        setting_name = self.advance().value

        return HelpSettingStatementNode(
            setting_name=setting_name,
            line_num=token.line,
            column=token.column
        )


def parse(tokens: List[Token]) -> ProgramNode:
    """
    Convenience function to parse tokens into AST

    Args:
        tokens: List of tokens from lexer

    Returns:
        ProgramNode representing the parsed program
    """
    parser = Parser(tokens)
    return parser.parse()
