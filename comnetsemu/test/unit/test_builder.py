#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: Test comnetsemu.builder module
"""

import os
import pathlib
import tempfile
import unittest

import comnetsemu.builder

UNIT_TEST_DIR = os.path.dirname(os.path.abspath(__file__))


class TestP4Builder(unittest.TestCase):
    """TestP4Builder"""

    def test_build_bmv2(self):
        p4_src = os.path.join(UNIT_TEST_DIR, "test.p4")
        # Do not use ./build: setuptools creates this directory in the source tree.
        with tempfile.TemporaryDirectory() as tmp_dir:
            self._test_build_bmv2(p4_src, os.path.join(tmp_dir, "p4build"))

    def _test_build_bmv2(self, p4_src, out_dir):
        p4_builder = comnetsemu.builder.P4Builder(p4_src=p4_src, out_dir=out_dir)
        with self.assertRaises(FileNotFoundError):
            p4_builder.build(mk_dir=False)
        out_dir_path = pathlib.Path(out_dir)
        json_out, p4runtime_files = p4_builder.build(mk_dir=True)
        self.assertTrue(json_out.is_file())
        self.assertTrue(p4runtime_files.is_file())
        assert json_out == out_dir_path / "test.json"
        assert (
            p4runtime_files
            == out_dir_path / f"test.{p4_builder.p4runtime_files_extension}"
        )
        p4_builder.clean()


if __name__ == "__main__":
    unittest.main(verbosity=2)
