#!/usr/bin/env python3 -m pytest
import os
import shutil
import tempfile
import threading
import subprocess
import pytest
from typing import List, Set


def _get_python_cmd() -> List[str]:
    import sys
    return [sys.executable, "-m", "markitdown"]


def _run_markitdown(args: List[str], cwd: str = None) -> subprocess.CompletedProcess:
    cmd = _get_python_cmd() + args
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
    )


class TestBatchConversion:
    """Tests for batch conversion mode"""

    def test_help_shows_batch_options(self):
        """Test that --help shows the new batch options"""
        result = _run_markitdown(["--help"])
        assert result.returncode == 0
        assert "--batch" in result.stdout or "--batch" in result.stderr
        assert "--output-dir" in result.stdout or "--output-dir" in result.stderr
        assert "--workers" in result.stdout or "--workers" in result.stderr

    def test_batch_missing_input_directory(self):
        """Test error when no input directory is provided for batch mode"""
        result = _run_markitdown(["--batch"])
        assert result.returncode != 0
        assert "directory" in result.stderr.lower() or "directory" in result.stdout.lower()

    def test_batch_nonexistent_input_directory(self):
        """Test error when input directory does not exist"""
        result = _run_markitdown(["--batch", "/nonexistent/path/to/dir"])
        assert result.returncode != 0

    def test_batch_convert_json_and_text_files(self):
        """Test batch conversion of simple json and text files"""
        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "input")
            output_dir = os.path.join(tmpdir, "output")
            os.makedirs(input_dir)

            with open(os.path.join(input_dir, "test1.json"), "w") as f:
                f.write('{"name": "test1", "value": 123}')

            with open(os.path.join(input_dir, "test2.txt"), "w") as f:
                f.write("Hello from test2.txt")

            subdir = os.path.join(input_dir, "subdir")
            os.makedirs(subdir)
            with open(os.path.join(subdir, "test3.json"), "w") as f:
                f.write('{"name": "test3", "nested": true}')

            result = _run_markitdown(["-b", input_dir, "-O", output_dir, "-w", "2"])

            assert result.returncode == 0, f"STDOUT: {result.stdout}\nSTDERR: {result.stderr}"

            assert os.path.exists(os.path.join(output_dir, "test1.json.md"))
            assert os.path.exists(os.path.join(output_dir, "test2.txt.md"))
            assert os.path.exists(os.path.join(output_dir, "subdir", "test3.json.md"))

            with open(os.path.join(output_dir, "test1.json.md"), "r") as f:
                content = f.read()
                assert "test1" in content
                assert "123" in content

            with open(os.path.join(output_dir, "subdir", "test3.json.md"), "r") as f:
                content = f.read()
                assert "test3" in content
                assert "nested" in content

    def test_batch_convert_with_unsupported_files(self):
        """Test that unsupported files are skipped and reported separately from conversion errors"""
        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "input")
            output_dir = os.path.join(tmpdir, "output")
            os.makedirs(input_dir)

            with open(os.path.join(input_dir, "test.json"), "w") as f:
                f.write('{"test": "data"}')

            with open(os.path.join(input_dir, "random.bin"), "wb") as f:
                f.write(bytes([0x00, 0x01, 0x02, 0x03, 0xFF, 0xFE]))

            result = _run_markitdown([input_dir, "-O", output_dir])

            assert os.path.exists(os.path.join(output_dir, "test.json.md"))

            assert "UNSUPPORTED" in result.stdout, f"Expected 'UNSUPPORTED' in output. STDOUT: {result.stdout}"
            assert "Unsupported format" in result.stdout or "unsupported format" in result.stdout.lower()

            assert "Success" in result.stdout
            assert "Failed" in result.stdout
            assert "Unsupported format" in result.stdout

    def test_batch_default_output_directory(self):
        """Test that default output directory is 'output'"""
        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "my_input")
            os.makedirs(input_dir)

            with open(os.path.join(input_dir, "data.json"), "w") as f:
                f.write('{"key": "value"}')

            result = _run_markitdown([input_dir], cwd=tmpdir)

            assert result.returncode == 0, f"STDOUT: {result.stdout}\nSTDERR: {result.stderr}"

            default_output = os.path.join(tmpdir, "output")
            assert os.path.exists(os.path.join(default_output, "data.json.md"))

    def test_batch_workers_parameter(self):
        """Test that workers parameter is accepted"""
        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "in")
            output_dir = os.path.join(tmpdir, "out")
            os.makedirs(input_dir)

            for i in range(5):
                with open(os.path.join(input_dir, f"file{i}.json"), "w") as f:
                    f.write(f'{{"index": {i}}}')

            result = _run_markitdown([input_dir, "-O", output_dir, "--workers", "3"])

            assert result.returncode == 0

            for i in range(5):
                assert os.path.exists(os.path.join(output_dir, f"file{i}.json.md"))

    def test_batch_concurrency_uses_multiple_threads(self):
        """
        Test that batch conversion actually uses multiple threads when workers > 1.
        This verifies that the ThreadPoolExecutor is working correctly.
        """
        from markitdown.__main__ import _set_thread_hook, _run_batch_conversion
        from markitdown import MarkItDown

        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "input")
            output_dir = os.path.join(tmpdir, "output")
            os.makedirs(input_dir)

            num_files = 20
            for i in range(num_files):
                with open(os.path.join(input_dir, f"file{i}.json"), "w") as f:
                    f.write(f'{{"index": {i}, "name": "test{i}"}}')

            thread_ids: Set[int] = set()
            lock = threading.Lock()

            def record_thread_id(tid: int):
                with lock:
                    thread_ids.add(tid)

            _set_thread_hook(record_thread_id)

            try:
                markitdown = MarkItDown()

                results, success_count, failure_count = _run_batch_conversion(
                    markitdown=markitdown,
                    input_dir=input_dir,
                    output_dir=output_dir,
                    workers=4,
                    keep_data_uris=False,
                    stream_info=None,
                )

                assert success_count == num_files
                assert failure_count == 0

                assert len(thread_ids) >= 2, (
                    f"Expected at least 2 different threads when using 4 workers, "
                    f"but only {len(thread_ids)} thread(s) were used. Thread IDs: {thread_ids}"
                )

                for i in range(num_files):
                    assert os.path.exists(os.path.join(output_dir, f"file{i}.json.md"))

            finally:
                _set_thread_hook(None)

    def test_batch_concurrent_directory_creation_race_condition(self):
        """
        Test that concurrent directory creation doesn't cause race conditions.
        This test specifically targets the bug where multiple threads trying to
        create the same output directory simultaneously could cause FileExistsError.
        
        The test creates many files in the same subdirectory, forcing all threads
        to compete for creating the same output directory.
        """
        from markitdown.__main__ import _run_batch_conversion
        from markitdown import MarkItDown

        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = os.path.join(tmpdir, "input")
            output_dir = os.path.join(tmpdir, "output")
            
            nested_subdir = os.path.join(input_dir, "level1", "level2", "level3")
            os.makedirs(nested_subdir)

            num_files = 100
            for i in range(num_files):
                with open(os.path.join(nested_subdir, f"file{i}.json"), "w") as f:
                    f.write(f'{{"index": {i}, "name": "test{i}"}}')

            markitdown = MarkItDown()

            for run in range(3):
                run_output_dir = os.path.join(output_dir, f"run_{run}")
                
                results, success_count, failure_count = _run_batch_conversion(
                    markitdown=markitdown,
                    input_dir=input_dir,
                    output_dir=run_output_dir,
                    workers=8,
                    keep_data_uris=False,
                    stream_info=None,
                )

                assert success_count == num_files, (
                    f"Run {run}: Expected {num_files} successful conversions, "
                    f"but got {success_count}. Failures: {failure_count}"
                )
                assert failure_count == 0, (
                    f"Run {run}: Expected 0 failures, but got {failure_count}. "
                    f"Failed files: {[r.input_path for r in results if not r.success]}"
                )

                for i in range(num_files):
                    expected_output = os.path.join(
                        run_output_dir, "level1", "level2", "level3", f"file{i}.json.md"
                    )
                    assert os.path.exists(expected_output), (
                        f"Run {run}: Expected output file does not exist: {expected_output}"
                    )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
