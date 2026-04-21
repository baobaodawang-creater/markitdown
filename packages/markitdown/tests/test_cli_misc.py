#!/usr/bin/env python3 -m pytest
import os
import tempfile
import subprocess
from markitdown import __version__

# This file contains CLI tests that are not directly tested by the FileTestVectors.
# This includes things like help messages, version numbers, and invalid flags.

TEST_FILES_DIR = os.path.join(os.path.dirname(__file__), "test_files")


def test_version() -> None:
    result = subprocess.run(
        ["python", "-m", "markitdown", "--version"], capture_output=True, text=True
    )

    assert result.returncode == 0, f"CLI exited with error: {result.stderr}"
    assert __version__ in result.stdout, f"Version not found in output: {result.stdout}"


def test_invalid_flag() -> None:
    result = subprocess.run(
        ["python", "-m", "markitdown", "--foobar"], capture_output=True, text=True
    )

    assert result.returncode != 0, f"CLI exited with error: {result.stderr}"
    assert (
        "unrecognized arguments" in result.stderr
    ), "Expected 'unrecognized arguments' to appear in STDERR"
    assert "SYNTAX" in result.stderr, "Expected 'SYNTAX' to appear in STDERR"


def test_output_file_already_exists_fails_without_force() -> None:
    """Test that the CLI fails when output file exists and --force is not used."""
    # Use a known test file
    test_input = os.path.join(TEST_FILES_DIR, "test.json")
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Create an existing output file
        output_file = os.path.join(tmp_dir, "output.md")
        with open(output_file, "w") as f:
            f.write("existing content")
        
        # Try to write to existing file without --force
        result = subprocess.run(
            [
                "python",
                "-m",
                "markitdown",
                "-o",
                output_file,
                test_input,
            ],
            capture_output=True,
            text=True,
        )

        # Should fail with non-zero exit code
        assert result.returncode != 0, f"CLI should have failed but exited with code 0"
        # Error message should mention existing file and --force
        assert "already exists" in result.stderr or "already exists" in result.stdout
        assert "--force" in result.stderr or "--force" in result.stdout or "-f" in result.stderr or "-f" in result.stdout
        # Original file content should be preserved
        with open(output_file, "r") as f:
            assert f.read() == "existing content", "Original file content was overwritten!"


def test_output_file_already_exists_succeeds_with_force() -> None:
    """Test that the CLI succeeds when output file exists and --force is used."""
    # Use a known test file
    test_input = os.path.join(TEST_FILES_DIR, "test.json")
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Create an existing output file
        output_file = os.path.join(tmp_dir, "output.md")
        with open(output_file, "w") as f:
            f.write("existing content")
        
        # Try to write to existing file with --force
        result = subprocess.run(
            [
                "python",
                "-m",
                "markitdown",
                "--force",
                "-o",
                output_file,
                test_input,
            ],
            capture_output=True,
            text=True,
        )

        # Should succeed
        assert result.returncode == 0, f"CLI exited with error: {result.stderr}"
        # Output file should exist
        assert os.path.exists(output_file), "Output file not created: {output_file}"
        # Original file content should be overwritten
        with open(output_file, "r") as f:
            content = f.read()
            assert content != "existing content", "File was not overwritten!"
            # Should contain converted content
            assert len(content) > 0, "Output file is empty"


def test_output_file_already_exists_succeeds_with_short_force() -> None:
    """Test that the CLI succeeds when output file exists and -f (short form) is used."""
    # Use a known test file
    test_input = os.path.join(TEST_FILES_DIR, "test.json")
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Create an existing output file
        output_file = os.path.join(tmp_dir, "output.md")
        with open(output_file, "w") as f:
            f.write("existing content")
        
        # Try to write to existing file with -f (short form)
        result = subprocess.run(
            [
                "python",
                "-m",
                "markitdown",
                "-f",
                "-o",
                output_file,
                test_input,
            ],
            capture_output=True,
            text=True,
        )

        # Should succeed
        assert result.returncode == 0, f"CLI exited with error: {result.stderr}"
        # Output file should exist
        assert os.path.exists(output_file), "Output file not created: {output_file}"
        # Original file content should be overwritten
        with open(output_file, "r") as f:
            content = f.read()
            assert content != "existing content", "File was not overwritten!"
            # Should contain converted content
            assert len(content) > 0, "Output file is empty"


def test_force_option_appears_in_help() -> None:
    """Test that --force option appears in help message."""
    result = subprocess.run(
        ["python", "-m", "markitdown", "--help"], capture_output=True, text=True
    )

    assert result.returncode == 0, f"CLI exited with error: {result.stderr}"
    assert "--force" in result.stdout or "-f" in result.stdout
    assert "overwrite" in result.stdout.lower()


if __name__ == "__main__":
    """Runs this file's tests from the command line."""
    test_version()
    test_invalid_flag()
    print("All tests passed!")
