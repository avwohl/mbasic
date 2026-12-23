"""CLI cases from docs/dev/MBASIC_521_INTERPRETER_REVIEW.md.

The expected BASIC results come from com/mbasic.com under cpmemu. Host file
formats, load messages and editor prompts are specific to the Python CLI.
"""
import itertools
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.target = self.directory / 'P.bas'
        self.target.write_text('100 PRINT 7\n')

    def cli(self, commands):
        result = subprocess.run(
            [sys.executable, '-S', str(ROOT / 'mbasic'), '--ui', 'cli'],
            cwd=self.directory, env={**os.environ, 'HOME': str(self.directory)},
            input=commands + '\nSYSTEM\n', text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        # Only remove CLI prompts. The spaces around numbers are significant.
        _, prompt, output = result.stdout.partition('Ok\n')
        self.assertTrue(prompt, result.stdout)
        return '\n'.join(line for line in output.splitlines()
                         if line not in ('Ok', 'Goodbye'))

    def program(self, code):
        return self.cli(code + '\nRUN')

    def test_failed_open_preserves_the_program(self):
        self.assertEqual(self.cli('10 PRINT 1\nRUN "MISSING"\nLIST'), 'File not found\n10 PRINT 1')
        for verb in ('RUN', 'LOAD', 'LOAD_R', 'CHAIN', 'MERGE'):
            with self.subTest(verb=verb):
                command = 'LOAD "MISSING",R' if verb == 'LOAD_R' else verb + ' "MISSING"'
                source = f'10 ON ERROR GOTO 100\n20 {command}\n30 PRINT 30:END\n100 PRINT ERR;ERL:END'
                self.assertEqual(self.program(source), ' 53  20 ')

    def test_binary_header_before_any_edit(self):
        for header, command in itertools.product(
                (b'\xff', b'\xfe'), ('LOAD "P"', 'RUN "P"', 'MERGE "P"', 'CHAIN MERGE "P",,DELETE 10-10')):
            with self.subTest(header=header, command=command):
                self.target.write_bytes(header + b'\x00\x00\x1a')
                self.assertEqual(self.cli(f'10 PRINT 1\n{command}\nLIST'), 'Bad file mode\n10 PRINT 1')

    def test_delete_needs_the_last_line(self):
        lines = '10 PRINT 1\n20 PRINT 2'
        for span in ('10-', '10-15', '15'):
            with self.subTest(span=span):
                self.assertEqual(self.cli(f'{lines}\nDELETE {span}\nLIST'), 'Illegal function call\n' + lines)
        self.assertEqual(self.cli(lines + '\nDELETE 15-20\nLIST'), '10 PRINT 1')

    def test_trailing_text_cannot_change_the_program(self):
        lines = '10 PRINT 1\n20 PRINT 2'
        for command in ('DELETE 10-20,30', 'DELETE 10+5', 'DELETE 10.5', 'LOAD "P"X',
                        'RUN "P"X', 'MERGE "P"X', 'CHAIN "P"X'):
            with self.subTest(command=command):
                self.assertEqual(self.cli(f'{lines}\n{command}\nLIST'), 'Syntax error\n' + lines)
        source = '10 ON ERROR GOTO 100\n20 DELETE 10-15\n30 END\n100 PRINT ERR;ERL:END'
        self.assertEqual(self.program(source), ' 5  20 ')
        self.assertEqual(self.program('10 PRINT 10\n20 DELETE 10\n30 PRINT 30'), ' 10 ')

    def test_restart_replaces_the_calling_program(self):
        for command in ('RUN "P"', 'RUN "P",R', 'LOAD "P",R'):
            with self.subTest(command=command):
                self.assertEqual(self.cli(command), 'Loaded from P.bas\n 7 ')
                self.assertEqual(self.program(f'10 PRINT 10\n20 {command}\n30 PRINT 30'),
                                 ' 10 \nLoaded from P.bas\n 7 ')
        self.assertEqual(self.program('10 PRINT 10\n20 LOAD "P"\n30 PRINT 30'), ' 10 \nLoaded from P.bas')
        self.assertEqual(self.program('10 PRINT 10\n20 RUN 40\n30 PRINT 30:END\n40 PRINT 40'), ' 10 \n 40 ')
        self.assertEqual(self.cli('10 PRINT 1\nMERGE "P"\nLIST'), '10 PRINT 1\n100 PRINT 7')
        self.assertEqual(self.cli('10 STOP\n20 IF 1 THEN RUN 40\n30 PRINT 30\n40 PRINT 40\nRUN\nCONT'),
                         'Break in 10\n 40 ')

        self.assertEqual(self.cli('RUN "P":PRINT 30'), 'Loaded from P.bas\n 7 ')
        self.assertEqual(self.program('10 ON ERROR GOTO 100:RUN 200\n100 PRINT ERR;ERL:END'),
                         'Undefined line number in 10')

    def test_continuation_after_edits(self):
        stopped = '10 PRINT 1\n20 STOP\n30 PRINT 3\nRUN\n'
        for change in ('CLEAR', 'DELETE 10', 'LOAD "P"', '15 X=2'):
            with self.subTest(change=change):
                self.assertTrue(self.cli(stopped + change + '\nCONT').endswith("Can't continue"))
        for change in ('DELETE 10-15', 'LOAD "MISSING"', '15 PRINT 40000%'):
            with self.subTest(change=change):
                self.assertTrue(self.cli(stopped + change + '\nCONT').endswith(' 3 '))

    def test_end_closes_channels(self):
        for tail, expected in ((':END', 'Bad file number'), (':STOP', 'Break in 10\n 0 '), ('', ' 0 ')):
            with self.subTest(tail=tail):
                self.assertEqual(self.cli(f'10 OPEN "O",1,"F.DAT"{tail}\nRUN\nPRINT LOC(1)'), expected)

    def test_chain_selects_typed_scalars_and_arrays(self):
        self.target.write_text('100 PRINT A(1);N\n')
        self.assertEqual(self.program('10 DIM A(5):A(1)=42:N=1\n20 COMMON A(),N\n30 CHAIN "P",100'), ' 42  1 ')
        self.target.write_text('100 PRINT A(1);A;A%;N\n')
        prefix = '10 DIM A(2):A(1)=7:A=5:A%=8:N=6\n'
        self.assertEqual(self.program(prefix + '20 CHAIN "P"\n30 COMMON A(),A%'), ' 7  0  8  0 ')
        self.assertEqual(self.program(prefix + '20 CHAIN "P",,ALL'), ' 7  5  8  6 ')
        self.assertEqual(self.program('10 COMMON N:CHAIN "P"'), 'Illegal function call in 10')

    def test_common_reports_the_declaration_line(self):
        source = '10 ON ERROR GOTO 100\n20 COMMON N\n30 CHAIN "P"\n40 END\n100 PRINT ERR;ERL:RESUME NEXT'
        self.assertEqual(self.program(source), ' 5  20 ')
        self.assertEqual(self.program('10 N=7:COMMON N\n20 COMMON N!\n30 CHAIN "P"'),
                         'Illegal function call in 20')
        self.target.write_text('100 PRINT N\n')
        self.assertEqual(self.program('10 N=7:IF 1 THEN COMMON N\n20 CHAIN "P"'), ' 0 ')
        self.assertEqual(self.program('10 N=7:IF 0 THEN X=1:COMMON N\n20 CHAIN "P"'), ' 7 ')

    def test_chain_merge_keeps_defaults(self):
        self.target.write_text('100 A=1.5:PRINT A:B(0)=1:PRINT B(0)\n')
        prefix = '10 DEFINT A:OPTION BASE 1:CHAIN '
        self.assertEqual(self.program(prefix + '"P",100'), ' 1.5 \n 1 ')
        self.assertEqual(self.program(prefix + 'MERGE "P",100'), ' 2 \nSubscript out of range in 100')

        prefix = '10 OPTION BASE 1:DIM A(2):A(1)=41:A(2)=42\n20 COMMON A():CHAIN '
        self.target.write_text('100 PRINT A(0);A(1);A(2)\n')
        self.assertEqual(self.program(prefix + '"P"'), ' 41  42 \nSubscript out of range in 100')
        self.target.write_text('100 PRINT A(1);A(2)\n')
        self.assertEqual(self.program(prefix + 'MERGE "P",100'), ' 41  42 ')

    def test_record_cursor_and_eof(self):
        self.assertEqual(self.program('10 OPEN "R",1,"F.DAT":GET 1,1:PRINT LOC(1);EOF(1)'), ' 1 -1 ')
        (self.directory / 'F.DAT').write_bytes(b'ABCDxx'.ljust(128))
        self.assertEqual(self.program('10 OPEN "R",1,"F.DAT":GET 1,2:PRINT EOF(1):GET 1,1:PRINT EOF(1)'),
                         '-1 \n 0 ')
        self.assertEqual(self.program('10 OPEN "R",1,"F.DAT",4:GET 1,1:PRINT INPUT$(2,#1);INPUT$(2,#1)'),
                         'ABCD')

    def test_sequential_bytes_and_ctrl_z(self):
        source = ('10 OPEN "O",1,"F.DAT":FOR I=0 TO 255:PRINT #1,CHR$(I);:NEXT:CLOSE\n'
                  '20 OPEN "I",1,"F.DAT":A$=INPUT$(26,1):PRINT LEN(A$);EOF(1)')
        self.assertEqual(self.program(source), ' 26 -1 ')
        self.assertEqual((self.directory / 'F.DAT').read_bytes(), bytes(range(256)))
        self.assertEqual(self.program('10 OPEN "O",1,"F.DAT":PRINT #1,CHR$(233);:CLOSE\n'
                                      '20 OPEN "I",1,"F.DAT":PRINT ASC(INPUT$(1,#1));EOF(1)'), ' 233 -1 ')
        self.cli('SET "cpm_line_endings" 1\n10 OPEN "O",1,"F.DAT":PRINT #1,CHR$(10):WRITE #1,2:CLOSE\nRUN')
        self.assertEqual((self.directory / 'F.DAT').read_bytes(), b'\n\r\n2\r\n')

    def test_error_location(self):
        for number in (32767, 32768, 40000, 65529):
            with self.subTest(number=number):
                self.assertEqual(self.program(f'10 ON ERROR GOTO 100:GOTO {number}\n'
                                              f'100 PRINT ERR;ERL:END\n{number} ERROR 5'), f' 5  {number} ')
        self.assertEqual(self.program('10 ON ERROR GOTO 100:GOTO 40000\n100 I%=ERL\n40000 PRINT SQR(-1)'),
                         'Overflow in 100')

    def test_user_functions(self):
        self.assertEqual(self.program("0 DEF FNA(X)=X+2:PRINT FNA(3)"), " 5 ")
        self.assertEqual(self.program('10 DEF FNA(X)=X+1:DEF FNA$(X$)=X$+"!":PRINT FNA(2);FNA$("A")'), ' 3 A!')
        self.assertEqual(self.cli('DEF FNA(X)=X'), 'Illegal direct')
        for call in ('FNA(1)', 'FNA(1,2,3)'):
            self.assertEqual(self.program(f'10 ON ERROR GOTO 20:DEF FNA(X,Y)=X:PRINT {call}\n20 PRINT ERR:END'), ' 2 ')
        for body, args in (('SQR(X)', '-1,2'), ('X', '1,40000')):
            with self.subTest(body=body):
                source = (f'10 X=7:DEF FNA(X,Y%)={body}:ON ERROR GOTO 100\n20 PRINT FNA({args})\n'
                          '30 PRINT X:END\n100 PRINT X:RESUME NEXT')
                self.assertEqual(self.program(source), ' 7 \n 7 ')

    def test_integer_literals(self):
        self.assertEqual(self.program('10 PRINT 1.9%*10;1.5%;-1.5%;2.49%'), ' 20  2 -2  2 ')
        for value in ('40000%', '-32768%', '32767.5%'):
            self.assertEqual(self.cli(f'10 PRINT 1\n10 PRINT {value}\nLIST'), 'Overflow\n10 PRINT 1')
        self.assertEqual(self.cli('10 DATA 40000%\nLIST'), '10 DATA 40000%')

    def test_contextual_names(self):
        names = 'AS ALL BASE OUTPUT HELP SET SHOW SETTINGS SHOWSETTINGS SETSETTING LIMITS REMARK TAB SPC'.split()
        lines = [f'{n} {name}=7:PRINT {name}' for n, name in enumerate(names, 1)]
        self.assertEqual(self.program('\n'.join(lines)), '\n'.join([' 7 '] * len(lines)))
        self.assertEqual(self.program('10 FOR OUTPUT=1 TO 2:PRINT OUTPUT:NEXT'), ' 1 \n 2 ')
        self.assertEqual(self.program('10 OPEN "F.DAT" FOR OUTPUT AS #1:PRINT #1,"OK":CLOSE'), '')
        self.assertEqual((self.directory / 'F.DAT').read_text(), 'OK\n')
        self.assertEqual(self.program('10 PRINT TAB (3);"X"'), ' 0 X')
        self.assertEqual(self.program('10 DIM A[2]:A[1]=4:PRINT A[1]'), ' 4 ')

    def test_grammar(self):
        self.assertEqual(self.program('10 IF 1,THEN PRINT 8\n20 IF 1,GOTO 40\n30 END\n40 PRINT 9'), ' 8 \n 9 ')
        ops = [''.join(p) for p in itertools.permutations('<=>')]
        terms = ['1=<2', '2=>1'] + [f'2{op}1' for op in ops]
        self.assertEqual(self.program('10 PRINT ' + ';'.join(terms)), '-1 ' * len(terms))
        self.assertEqual(self.program('10 PRINT 1+NOT 0;.;1 2;1. 2 3'), ' 0  0  12  1.23 ')
        for code in ('RETURN 10', 'PRINT 2<<1', 'A' * 41 + '=1'):
            with self.subTest(code=code):
                self.assertEqual(self.program(f'10 ON ERROR GOTO 20:{code}\n20 PRINT ERR:END'), ' 2 ')
        self.assertEqual(self.program('10 ON ERROR GOTO 20:PRINT 1E2#\n20 PRINT ERR:END'), ' 100  2 ')

    def test_data_after_colon(self):
        for condition in (0, 1):
            source = f'10 IF {condition} THEN X=1:DATA 7\n20 READ A:RESTORE 10:READ B:PRINT A;B'
            self.assertEqual(self.program(source), ' 7  7 ')
        self.assertEqual(self.program('10 IF 0 THEN DATA 7\n20 READ A'), 'Out of DATA in 20')

    def test_print_using(self):
        cases = [
            ('"#";"A"', 'Type mismatch in 10'), ('"!";7', 'Type mismatch in 10'),
            ('1;2', 'Type mismatch in 10'), ('"#";', 'Missing operand in 10'),
            ('"A#B#";1;SQR(-1)', 'A1B\nIllegal function call in 10'),
            ('"#";"1";SQR(-1)', 'Type mismatch in 10'), ('"A#";POS(0)', 'A2'),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(self.program('10 PRINT USING ' + args), expected)
        for args, expected in [('"A#B#";1,,2', 'A1B 2 '), ('"A#B#";1 "x"', 'A1 2 ')]:
            self.assertEqual(self.program(f'10 ON ERROR GOTO 20:PRINT USING {args}\n20 PRINT ERR:END'), expected)
        self.assertEqual(self.program('10 WIDTH 5:PRINT USING "&";"ABCDEFG"'), 'ABCDE\nFG')
        self.assertEqual(self.program('10 PRINT "PRE"; USING "##";1'), 'PRE 1')
        self.assertEqual(self.program('10 OPEN "O",1,"F.DAT":PRINT #1,"PRE"; USING "A#B#";1;"x"'),
                         'Type mismatch in 10')
        self.assertEqual((self.directory / 'F.DAT').read_bytes(), b'PREA1B')

    def test_cursor(self):
        for item in ('SPC(2)', 'TAB(4)'):
            self.assertEqual(self.program(f'10 PRINT "A";{item}:PRINT "B"'), 'A  B')
        self.assertEqual(self.cli('10 LINE INPUT;"Q";A$:PRINT POS(0);A$\nRUN\nA,B'), 'Q 5 A,B')

    def test_editor(self):
        self.assertEqual(self.cli('10 PRINT 1\n20 PRINT 2\nLIST .\nDELETE .\nLIST'), '20 PRINT 2\n10 PRINT 1')
        self.assertTrue(self.cli('10 PRINT "FOO"\nEDIT .\nSOIY\x1b\nLIST').endswith('10 PRINT "FYOO"'))
        self.assertTrue(self.cli('10 PRINT "FOO"\nEDIT .\n2D\nLIST').endswith('10 INT "FOO"'))
        self.assertTrue(self.cli('10 PRINT "FOO"\nEDIT .\nKO\nLIST').endswith('10 OO"'))
        self.assertIn('35 PRINT 4', self.cli('AUTO 20,5\nPRINT 2\n\nAUTO 30,\nPRINT 3\nPRINT 4\n\nLIST'))
        self.assertIn('255 characters', self.cli('10 REM ' + 'A' * 249))


if __name__ == '__main__':
    unittest.main()
