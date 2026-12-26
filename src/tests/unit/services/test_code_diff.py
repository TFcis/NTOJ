import unittest

from utils.code_diff import diff_source_files


class TestCodeDiff(unittest.TestCase):
    def test_pairs_files_with_the_same_stem(self):
        self.assertEqual(list(diff_source_files(
            {'main.cpp': 'old\n', 'helper.cpp': 'unchanged\n', 'extra.cpp': 'extra\n'},
            {'main.py': 'new\n', 'helper.cpp': 'unchanged\n', 'util.cpp': 'util\n'},
        )), [
            ('extra.cpp', None, ['@@ -1 +0,0 @@', '-extra']),
            ('helper.cpp', 'helper.cpp', []),
            ('main.cpp', 'main.py', ['@@ -1 +1 @@', '-old', '+new']),
            (None, 'util.cpp', ['@@ -0,0 +1 @@', '+util']),
        ])

    def test_reports_missing_final_newline(self):
        self.assertEqual(list(diff_source_files(
            {'main.py': 'line'}, {'main.py': 'line\n'},
        )), [
            ('main.py', 'main.py', ['@@ -1 +1 @@', '-line', '\\ No newline at end of file', '+line']),
        ])
