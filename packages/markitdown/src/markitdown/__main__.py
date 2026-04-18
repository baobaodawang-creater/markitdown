# SPDX-FileCopyrightText: 2024-present Adam Fourney <adamfo@microsoft.com>
#
# SPDX-License-Identifier: MIT
import argparse
import sys
import codecs
import os
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from textwrap import dedent
from typing import List, Optional, Tuple, Callable, Any
from importlib.metadata import entry_points
from .__about__ import __version__
from ._markitdown import MarkItDown, StreamInfo, DocumentConverterResult
from ._exceptions import UnsupportedFormatException, FileConversionException

_print_lock = threading.Lock()

_thread_hook: Optional[Callable[[int], Any]] = None


def _set_thread_hook(hook: Optional[Callable[[int], Any]] = None) -> None:
    """
    Internal testing hook: called in each worker thread before converting a file.
    Used to verify that multiple threads are actually being used.
    """
    global _thread_hook
    _thread_hook = hook


def _locked_print(*args, **kwargs) -> None:
    """Thread-safe print function"""
    with _print_lock:
        print(*args, **kwargs)


def main():
    parser = argparse.ArgumentParser(
        description="Convert various file formats to markdown.",
        prog="markitdown",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        usage=dedent(
            """
            SYNTAX:

                markitdown <OPTIONAL: FILENAME OR DIRECTORY>
                If FILENAME is empty, markitdown reads from stdin.
                If a DIRECTORY is provided (or --batch is used), markitdown performs batch conversion.

            SINGLE FILE EXAMPLE:

                markitdown example.pdf

                OR

                cat example.pdf | markitdown

                OR

                markitdown < example.pdf

                OR to save to a file use

                markitdown example.pdf -o example.md

                OR

                markitdown example.pdf > example.md

            BATCH CONVERSION EXAMPLE:

                markitdown ./input_directory --output-dir ./output_directory

                OR

                markitdown --batch ./input_directory -O ./output_directory --workers 8
            """
        ).strip(),
    )

    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="show the version number and exit",
    )

    parser.add_argument(
        "-o",
        "--output",
        help="Output file name. If not provided, output is written to stdout.",
    )

    parser.add_argument(
        "-x",
        "--extension",
        help="Provide a hint about the file extension (e.g., when reading from stdin).",
    )

    parser.add_argument(
        "-m",
        "--mime-type",
        help="Provide a hint about the file's MIME type.",
    )

    parser.add_argument(
        "-c",
        "--charset",
        help="Provide a hint about the file's charset (e.g, UTF-8).",
    )

    parser.add_argument(
        "-d",
        "--use-docintel",
        action="store_true",
        help="Use Document Intelligence to extract text instead of offline conversion. Requires a valid Document Intelligence Endpoint.",
    )

    parser.add_argument(
        "-e",
        "--endpoint",
        type=str,
        help="Document Intelligence Endpoint. Required if using Document Intelligence.",
    )

    parser.add_argument(
        "-p",
        "--use-plugins",
        action="store_true",
        help="Use 3rd-party plugins to convert files. Use --list-plugins to see installed plugins.",
    )

    parser.add_argument(
        "--list-plugins",
        action="store_true",
        help="List installed 3rd-party plugins. Plugins are loaded when using the -p or --use-plugin option.",
    )

    parser.add_argument(
        "--keep-data-uris",
        action="store_true",
        help="Keep data URIs (like base64-encoded images) in the output. By default, data URIs are truncated.",
    )

    parser.add_argument(
        "-b",
        "--batch",
        action="store_true",
        help="Enable batch conversion mode. Treat the input as a directory to scan for files.",
    )

    parser.add_argument(
        "-O",
        "--output-dir",
        default="output",
        help="Output directory for batch conversion. Defaults to 'output' in the current working directory.",
    )

    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=4,
        help="Number of parallel workers for batch conversion. Defaults to 4.",
    )

    parser.add_argument("filename", nargs="?")
    args = parser.parse_args()

    # Parse the extension hint
    extension_hint = args.extension
    if extension_hint is not None:
        extension_hint = extension_hint.strip().lower()
        if len(extension_hint) > 0:
            if not extension_hint.startswith("."):
                extension_hint = "." + extension_hint
        else:
            extension_hint = None

    # Parse the mime type
    mime_type_hint = args.mime_type
    if mime_type_hint is not None:
        mime_type_hint = mime_type_hint.strip()
        if len(mime_type_hint) > 0:
            if mime_type_hint.count("/") != 1:
                _exit_with_error(f"Invalid MIME type: {mime_type_hint}")
        else:
            mime_type_hint = None

    # Parse the charset
    charset_hint = args.charset
    if charset_hint is not None:
        charset_hint = charset_hint.strip()
        if len(charset_hint) > 0:
            try:
                charset_hint = codecs.lookup(charset_hint).name
            except LookupError:
                _exit_with_error(f"Invalid charset: {charset_hint}")
        else:
            charset_hint = None

    stream_info = None
    if (
        extension_hint is not None
        or mime_type_hint is not None
        or charset_hint is not None
    ):
        stream_info = StreamInfo(
            extension=extension_hint, mimetype=mime_type_hint, charset=charset_hint
        )

    if args.list_plugins:
        # List installed plugins, then exit
        print("Installed MarkItDown 3rd-party Plugins:\n")
        plugin_entry_points = list(entry_points(group="markitdown.plugin"))
        if len(plugin_entry_points) == 0:
            print("  * No 3rd-party plugins installed.")
            print(
                "\nFind plugins by searching for the hashtag #markitdown-plugin on GitHub.\n"
            )
        else:
            for entry_point in plugin_entry_points:
                print(f"  * {entry_point.name:<16}\t(package: {entry_point.value})")
            print(
                "\nUse the -p (or --use-plugins) option to enable 3rd-party plugins.\n"
            )
        sys.exit(0)

    if args.use_docintel:
        if args.endpoint is None:
            _exit_with_error(
                "Document Intelligence Endpoint is required when using Document Intelligence."
            )
        elif args.filename is None:
            _exit_with_error("Filename is required when using Document Intelligence.")

        markitdown = MarkItDown(
            enable_plugins=args.use_plugins, docintel_endpoint=args.endpoint
        )
    else:
        markitdown = MarkItDown(enable_plugins=args.use_plugins)

    if _is_batch_mode(args):
        if args.filename is None:
            _exit_with_error("Input directory is required for batch conversion.")

        _, success_count, failure_count = _run_batch_conversion(
            markitdown=markitdown,
            input_dir=args.filename,
            output_dir=args.output_dir,
            workers=args.workers,
            keep_data_uris=args.keep_data_uris,
            stream_info=stream_info,
        )

        if failure_count > 0:
            sys.exit(1)
        sys.exit(0)
    else:
        if args.filename is None:
            result = markitdown.convert_stream(
                sys.stdin.buffer,
                stream_info=stream_info,
                keep_data_uris=args.keep_data_uris,
            )
        else:
            result = markitdown.convert(
                args.filename, stream_info=stream_info, keep_data_uris=args.keep_data_uris
            )

        _handle_output(args, result)


def _handle_output(args, result: DocumentConverterResult):
    """Handle output to stdout or file"""
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(result.markdown)
    else:
        # Handle stdout encoding errors more gracefully
        print(
            result.markdown.encode(sys.stdout.encoding, errors="replace").decode(
                sys.stdout.encoding
            )
        )


def _exit_with_error(message: str):
    print(message)
    sys.exit(1)


@dataclass
class BatchConversionResult:
    """Result of a single file conversion in batch mode"""

    input_path: str
    output_path: Optional[str] = None
    success: bool = False
    error_message: Optional[str] = None
    exception_type: Optional[str] = None
    is_unsupported_format: bool = False


def _collect_files(input_dir: str) -> List[str]:
    """Recursively collect all files from a directory"""
    collected_files: List[str] = []

    if not os.path.isdir(input_dir):
        return collected_files

    for root, _, files in os.walk(input_dir):
        for filename in files:
            full_path = os.path.join(root, filename)
            if os.path.isfile(full_path):
                collected_files.append(full_path)

    return collected_files


def _get_output_path(
    input_path: str, input_dir: str, output_dir: str
) -> str:
    """
    Determine the output path for a converted file, preserving directory structure.
    The output file will have .md extension appended.
    """
    input_dir = os.path.abspath(input_dir)
    input_path = os.path.abspath(input_path)

    rel_path = os.path.relpath(input_path, input_dir)
    output_rel_path = rel_path + ".md"
    output_path = os.path.join(output_dir, output_rel_path)

    return os.path.abspath(output_path)


def _convert_single_file(
    markitdown: MarkItDown,
    input_path: str,
    input_dir: str,
    output_dir: str,
    keep_data_uris: bool,
    stream_info: Optional[StreamInfo] = None,
) -> BatchConversionResult:
    """
    Convert a single file and write the output.
    Returns a BatchConversionResult with success/failure info.
    """
    global _thread_hook
    if _thread_hook is not None:
        try:
            _thread_hook(threading.get_ident())
        except Exception:
            pass

    result = BatchConversionResult(input_path=input_path)

    try:
        output_path = _get_output_path(input_path, input_dir, output_dir)
        result.output_path = output_path

        output_dirname = os.path.dirname(output_path)
        if output_dirname and not os.path.exists(output_dirname):
            os.makedirs(output_dirname, exist_ok=True)

        conversion_result = markitdown.convert(
            input_path, stream_info=stream_info, keep_data_uris=keep_data_uris
        )

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(conversion_result.markdown)

        result.success = True

    except UnsupportedFormatException:
        result.success = False
        result.error_message = "Unsupported file format"
        result.exception_type = "UnsupportedFormatException"
        result.is_unsupported_format = True
    except FileConversionException as e:
        result.success = False
        result.error_message = str(e)
        result.exception_type = "FileConversionException"
        result.is_unsupported_format = False
    except Exception as e:
        result.success = False
        result.error_message = str(e)
        result.exception_type = type(e).__name__
        result.is_unsupported_format = False

    return result


def _run_batch_conversion(
    markitdown: MarkItDown,
    input_dir: str,
    output_dir: str,
    workers: int,
    keep_data_uris: bool,
    stream_info: Optional[StreamInfo] = None,
) -> Tuple[List[BatchConversionResult], int, int]:
    """
    Run batch conversion using a thread pool.
    Returns (all_results, success_count, failure_count)
    """
    if not os.path.isdir(input_dir):
        _exit_with_error(f"Input directory does not exist or is not a directory: {input_dir}")

    input_dir = os.path.abspath(input_dir)
    output_dir = os.path.abspath(output_dir)

    if not os.path.exists(output_dir):
        os.makedirs(output_dir, exist_ok=True)

    files = _collect_files(input_dir)

    if not files:
        _locked_print(f"No files found in directory: {input_dir}")
        return [], 0, 0

    _locked_print(f"Found {len(files)} files to convert. Using {workers} workers.")
    _locked_print(f"Input directory: {input_dir}")
    _locked_print(f"Output directory: {output_dir}")
    _locked_print("-" * 60)

    results: List[BatchConversionResult] = []
    success_count = 0
    unsupported_count = 0
    conversion_error_count = 0

    def make_converter(file_path: str):
        return lambda: _convert_single_file(
            markitdown=markitdown,
            input_path=file_path,
            input_dir=input_dir,
            output_dir=output_dir,
            keep_data_uris=keep_data_uris,
            stream_info=stream_info,
        )

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(make_converter(file_path)): file_path
            for file_path in files
        }

        completed = 0
        for future in as_completed(futures):
            file_path = futures[future]
            try:
                result = future.result()
                results.append(result)

                if result.success:
                    success_count += 1
                    _locked_print(f"[OK] {file_path}")
                else:
                    if result.is_unsupported_format:
                        unsupported_count += 1
                        _locked_print(f"[UNSUPPORTED] {file_path}: {result.error_message}")
                    else:
                        conversion_error_count += 1
                        _locked_print(f"[ERROR] {file_path}: {result.error_message}")
            except Exception as e:
                conversion_error_count += 1
                results.append(
                    BatchConversionResult(
                        input_path=file_path,
                        success=False,
                        error_message=str(e),
                        exception_type=type(e).__name__,
                        is_unsupported_format=False,
                    )
                )
                _locked_print(f"[ERROR] {file_path}: Unexpected error: {e}")

            completed += 1
            if completed % 10 == 0 or completed == len(files):
                _locked_print(f"Progress: {completed}/{len(files)} files processed")

    failure_count = unsupported_count + conversion_error_count

    _locked_print("-" * 60)
    _locked_print(f"Conversion complete!")
    _locked_print(f"  Success:    {success_count}")
    if failure_count > 0:
        _locked_print(f"  Failed:     {failure_count}")
        _locked_print(f"    - Unsupported format: {unsupported_count}")
        _locked_print(f"    - Conversion error:   {conversion_error_count}")
    else:
        _locked_print(f"  Failed:     {failure_count}")

    if failure_count > 0:
        if unsupported_count > 0:
            _locked_print("\nUnsupported formats (skipped):")
            for result in results:
                if not result.success and result.is_unsupported_format:
                    _locked_print(f"  - {result.input_path}")

        if conversion_error_count > 0:
            _locked_print("\nConversion errors (failed to process):")
            for result in results:
                if not result.success and not result.is_unsupported_format:
                    _locked_print(f"  - {result.input_path}")
                    if result.error_message:
                        _locked_print(f"    Error: {result.error_message}")

    return results, success_count, failure_count


def _is_batch_mode(args) -> bool:
    """
    Determine if we should run in batch mode.
    Returns True if:
    1. --batch flag is explicitly set, OR
    2. The filename argument is a directory
    """
    if args.batch:
        return True
    if args.filename and os.path.isdir(args.filename):
        return True
    return False


if __name__ == "__main__":
    main()
