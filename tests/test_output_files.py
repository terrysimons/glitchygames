"""Tests for the output-file checks and writes (glitchygames/output_files.py).

The engine-level refusals (an unwritable --record-trace, --rebaseline or --replay-digest file)
are tested through the engine in tests/world/test_gameplay_recording.py and
tests/world/test_gameplay_replay.py; these tests pin the helper's own file handling.
"""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

from glitchygames.output_files import (
    destination_refusal,
    output_refusal,
    publish_aside,
    write_aside_then_replace,
    write_text_whole,
)
from tests.interrupted_writes import cut_writes_short

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


def _windows_access_denied() -> PermissionError:
    """What Windows raises when a rename's target is read-only (ERROR_ACCESS_DENIED, 5)."""

    class WindowsPermissionError(PermissionError):
        winerror = 5

    return WindowsPermissionError(errno.EACCES, 'Access is denied')


class TestReplacingAReadOnlyFileOnWindows:
    """Windows refuses to rename over a read-only file; POSIX does not (owner decision 2026-12-28).

    macOS and Linux cannot run Windows, so ``Path.replace`` is faked from the Windows contract:
    ``PermissionError`` ([WinError 5] Access is denied) while the target is read-only.
    """

    @staticmethod
    def refuse_while_read_only(mocker):
        """Fake ``Path.replace`` as Windows has it; return the mock to count calls."""
        real_replace = Path.replace

        def replace(self: Path, target: Path) -> Path:
            if Path(target).exists() and not os.access(target, os.W_OK):
                raise _windows_access_denied()
            return real_replace(self, target)

        return mocker.patch.object(Path, 'replace', autospec=True, side_effect=replace)

    def test_a_read_only_file_is_made_writable_and_replaced_once_more(
        self, mocker, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'golden.jsonl.gz'
        destination.write_bytes(b'the old NEW')
        destination.chmod(0o444)
        mocker.patch.object(sys, 'platform', 'win32')
        replace = self.refuse_while_read_only(mocker)

        write_aside_then_replace(
            destination=destination,
            write=lambda aside: aside.write_bytes(b'the new one'),
            replace_existing=True,
        )

        assert destination.read_bytes() == b'the new one'
        assert replace.call_count == 2
        assert list(tmp_path.iterdir()) == [destination]

    def test_a_read_only_file_that_is_also_locked_gets_its_bit_back_and_the_error(
        self, mocker, tmp_path: Path
    ) -> None:
        """Read-only and held by another process: one retry, then the file is as it was."""
        destination = tmp_path / 'golden.jsonl.gz'
        destination.write_bytes(b'the old NEW')
        destination.chmod(0o444)
        mocker.patch.object(sys, 'platform', 'win32')
        replace = mocker.patch.object(
            Path, 'replace', autospec=True, side_effect=_windows_access_denied()
        )

        with pytest.raises(PermissionError, match='Access is denied'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'the new one'),
                replace_existing=True,
            )

        assert replace.call_count == 2
        assert stat.S_IMODE(destination.stat().st_mode) == 0o444
        assert destination.read_bytes() == b'the old NEW'
        assert list(tmp_path.iterdir()) == [destination]

    def test_a_writable_file_that_is_locked_is_raised_at_once_with_no_chmod(
        self, mocker, tmp_path: Path
    ) -> None:
        """A share violation on a writable file: nothing to clear, one attempt, no chmod."""
        destination = tmp_path / 'golden.jsonl.gz'
        destination.write_bytes(b'the old NEW')
        mocker.patch.object(sys, 'platform', 'win32')
        replace = mocker.patch.object(
            Path, 'replace', autospec=True, side_effect=_windows_access_denied()
        )
        chmod = mocker.patch.object(Path, 'chmod', autospec=True)

        with pytest.raises(PermissionError, match='Access is denied'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'the new one'),
                replace_existing=True,
            )

        assert replace.call_count == 1
        chmod.assert_not_called()
        assert destination.read_bytes() == b'the old NEW'

    def test_a_refusal_off_windows_is_raised_as_itself_and_nothing_is_changed(
        self, mocker, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'golden.jsonl.gz'
        destination.write_bytes(b'the old NEW')
        destination.chmod(0o444)
        mocker.patch.object(sys, 'platform', 'linux')
        replace = mocker.patch.object(
            Path, 'replace', autospec=True, side_effect=PermissionError(errno.EACCES, 'refused')
        )

        with pytest.raises(PermissionError, match='refused'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'the new one'),
                replace_existing=True,
            )

        assert replace.call_count == 1
        assert stat.S_IMODE(destination.stat().st_mode) == 0o444

    def test_a_symbolic_link_is_never_changed_and_its_refusal_is_raised(
        self, mocker, tmp_path: Path
    ) -> None:
        """Only the one regular file is made writable, never a link's target."""
        target = tmp_path / 'target.txt'
        target.write_bytes(b'target')
        target.chmod(0o444)
        destination = tmp_path / 'link.txt'
        destination.symlink_to(target)
        mocker.patch.object(sys, 'platform', 'win32')
        replace = mocker.patch.object(
            Path, 'replace', autospec=True, side_effect=_windows_access_denied()
        )

        with pytest.raises(PermissionError, match='Access is denied'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'new'),
                replace_existing=True,
            )

        assert replace.call_count == 1
        assert stat.S_IMODE(target.stat().st_mode) == 0o444

    def test_a_refusal_with_nothing_at_the_destination_is_raised(
        self, mocker, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'absent.txt'
        mocker.patch.object(sys, 'platform', 'win32')
        replace = mocker.patch.object(
            Path, 'replace', autospec=True, side_effect=_windows_access_denied()
        )

        with pytest.raises(PermissionError, match='Access is denied'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'new'),
                replace_existing=True,
            )

        assert replace.call_count == 1


class TestADirectoryDestinationIsRefusedTheSameEverywhere:
    """Windows says only "Access is denied" for a directory: the check comes before the rename."""

    def test_a_directory_raises_is_a_directory_error_before_any_rename(
        self, mocker, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'golden.jsonl.gz'
        destination.mkdir()
        mocker.patch.object(sys, 'platform', 'win32')
        replace = mocker.patch.object(Path, 'replace', autospec=True)

        with pytest.raises(IsADirectoryError, match=r'[Dd]irectory'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'new'),
                replace_existing=True,
            )

        replace.assert_not_called()
        assert destination.is_dir()
        assert list(tmp_path.iterdir()) == [destination]

    def test_a_symbolic_link_to_a_directory_is_refused_like_a_directory(
        self, mocker, tmp_path: Path
    ) -> None:
        """Windows cannot replace a directory link (WinError 5): no platform does."""
        folder = tmp_path / 'folder'
        folder.mkdir()
        destination = tmp_path / 'link'
        destination.symlink_to(folder, target_is_directory=True)
        replace = mocker.patch.object(Path, 'replace', autospec=True)

        with pytest.raises(IsADirectoryError, match=r'[Dd]irectory'):
            write_aside_then_replace(
                destination=destination,
                write=lambda aside: aside.write_bytes(b'new'),
                replace_existing=True,
            )

        replace.assert_not_called()
        assert destination.is_symlink()
        assert folder.is_dir()
        assert sorted(path.name for path in tmp_path.iterdir()) == ['folder', 'link']

    def test_a_symbolic_link_to_a_file_is_replaced_itself_and_its_target_kept(
        self, tmp_path: Path
    ) -> None:
        """The rename replaces the link, never what it points to (as before)."""
        target = tmp_path / 'target.txt'
        target.write_bytes(b'target')
        destination = tmp_path / 'link'
        destination.symlink_to(target)

        write_aside_then_replace(
            destination=destination,
            write=lambda aside: aside.write_bytes(b'new'),
            replace_existing=True,
        )

        assert not destination.is_symlink()
        assert destination.read_bytes() == b'new'
        assert target.read_bytes() == b'target'

    def test_publish_aside_keeps_the_finished_partial_file_when_it_refuses(
        self, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'golden.jsonl.gz'
        destination.mkdir()
        aside = tmp_path / 'golden.jsonl.gz.partial'
        aside.write_bytes(b'finished')

        with pytest.raises(IsADirectoryError):
            publish_aside(aside=aside, destination=destination, replace_existing=True)

        assert aside.read_bytes() == b'finished'


class TestDestinationRefusal:
    """destination_refusal checks only what a rename over the final name needs."""

    def test_a_directory_is_refused(self, tmp_path: Path) -> None:
        assert destination_refusal(path=tmp_path) == f'{tmp_path} is a directory'

    def test_a_read_only_file_in_a_writable_folder_can_be_replaced(self, tmp_path: Path) -> None:
        """A rename needs the folder's permission, not the file's: not refused, not opened."""
        destination = tmp_path / 'golden.jsonl.gz'
        destination.write_bytes(b'the old NEW')
        destination.chmod(0o444)

        assert destination_refusal(path=destination) is None
        assert destination.read_bytes() == b'the old NEW'
        write_aside_then_replace(
            destination=destination,
            write=lambda aside: aside.write_bytes(b'the new one'),
            replace_existing=True,
        )
        assert destination.read_bytes() == b'the new one'

    def test_an_absent_file_is_not_created_by_the_check(self, tmp_path: Path) -> None:
        destination = tmp_path / 'golden.jsonl.gz'

        assert destination_refusal(path=destination) is None
        assert list(tmp_path.iterdir()) == []


class TestOutputRefusal:
    """output_refusal checks a file can be written and leaves what it found as it was."""

    def test_a_new_file_is_writable_and_not_left_behind(self, tmp_path: Path) -> None:
        """A file the check created is removed again; the parent directories it made stay."""
        output_path = tmp_path / 'nested' / 'recording.jsonl.gz'

        assert output_refusal(path=output_path, replace_existing=True) is None
        assert not output_path.exists()
        assert output_path.parent.is_dir()

    def test_an_existing_file_is_writable_and_kept_unchanged(self, tmp_path: Path) -> None:
        """A file that was already there is not removed, and its contents are not touched."""
        output_path = tmp_path / 'recording.jsonl.gz'
        output_path.write_bytes(b'earlier contents')

        assert output_refusal(path=output_path, replace_existing=True) is None
        assert output_path.read_bytes() == b'earlier contents'

    def test_a_directory_is_refused(self, tmp_path: Path) -> None:
        """A directory cannot be an output file: the reason names the path."""
        assert output_refusal(path=tmp_path, replace_existing=True) == f'{tmp_path} is a directory'
        assert output_refusal(path=tmp_path, replace_existing=False) == f'{tmp_path} is a directory'

    def test_a_new_file_means_a_new_file_so_a_file_there_is_refused_and_not_truncated(
        self, tmp_path: Path
    ) -> None:
        """``replace_existing=False``: a name taken is refused naming it, its bytes untouched."""
        output_path = tmp_path / 'recording.jsonl.gz'
        output_path.write_bytes(b'earlier contents')

        assert output_refusal(path=output_path, replace_existing=False) == (
            f'{output_path}: already exists; not replacing it'
        )
        assert output_path.read_bytes() == b'earlier contents'

    def test_a_dangling_symbolic_link_is_a_name_taken(self, tmp_path: Path) -> None:
        """A link whose target is missing is refused too, and nothing is created through it."""
        link = tmp_path / 'link.jsonl.gz'
        link.symlink_to(tmp_path / 'missing-target')

        assert output_refusal(path=link, replace_existing=False) is not None
        assert not (tmp_path / 'missing-target').exists()

    def test_a_new_path_is_accepted_when_new_files_are_meant(self, tmp_path: Path) -> None:
        """No file there: nothing to refuse, and nothing left behind."""
        output_path = tmp_path / 'fresh.jsonl.gz'

        assert output_refusal(path=output_path, replace_existing=False) is None
        assert not output_path.exists()


class TestWriteAsideWithoutReplacing:
    """``replace_existing=False`` publishes a new file whole and never replaces a name."""

    @staticmethod
    def write_text(text: str):
        """Build a writer of ``text``.

        Returns:
            A function writing the text to the path it is given.
        """
        return lambda aside: aside.write_text(text, encoding='utf-8')

    def test_a_new_name_is_published_and_no_partial_file_is_left(self, tmp_path: Path) -> None:
        destination = tmp_path / 'new.txt'

        write_aside_then_replace(
            destination=destination, write=self.write_text('whole\n'), replace_existing=False
        )

        assert destination.read_text(encoding='utf-8') == 'whole\n'
        assert [path.name for path in tmp_path.iterdir()] == ['new.txt']

    def test_a_name_taken_raises_and_keeps_the_file_and_leaves_no_partial_file(
        self, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'taken.txt'
        destination.write_text('mine\n', encoding='utf-8')

        with pytest.raises(FileExistsError):
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        assert destination.read_text(encoding='utf-8') == 'mine\n'
        assert [path.name for path in tmp_path.iterdir()] == ['taken.txt']

    @pytest.fixture
    def no_hard_links(self, mocker, request):
        """Make ``os.link`` fail as a file system without hard links does (EPERM, EXDEV...)."""
        mocker.patch(
            'glitchygames.output_files.os.link',
            side_effect=OSError(request.param, os.strerror(request.param)),
        )

    @pytest.mark.parametrize(
        'no_hard_links',
        [errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EMLINK, errno.ENOSYS],
        indirect=True,
    )
    def test_without_hard_links_a_new_file_is_published_by_an_exclusive_copy(
        self, no_hard_links, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'new.txt'

        write_aside_then_replace(
            destination=destination, write=self.write_text('new\n'), replace_existing=False
        )

        assert destination.read_text(encoding='utf-8') == 'new\n'
        assert [path.name for path in tmp_path.iterdir()] == ['new.txt']

    @pytest.mark.parametrize('winerror', [1, 50])
    def test_a_windows_file_system_without_hard_links_falls_back_too(
        self, mocker, tmp_path: Path, winerror: int
    ) -> None:
        """CreateHardLink's ERROR_INVALID_FUNCTION and ERROR_NOT_SUPPORTED (on Windows only)."""

        class WindowsLinkError(OSError):
            def __init__(self, windows_error: int) -> None:
                super().__init__(errno.EINVAL, 'not supported')
                self.winerror = windows_error

        error = WindowsLinkError(winerror)
        mocker.patch('glitchygames.output_files.os.link', side_effect=error)
        # The module is imported already: only the platform check changes
        mocker.patch.object(sys, 'platform', 'win32')
        destination = tmp_path / 'new.txt'

        write_aside_then_replace(
            destination=destination, write=self.write_text('new\n'), replace_existing=False
        )

        assert destination.read_text(encoding='utf-8') == 'new\n'

    @pytest.mark.parametrize('winerror', [5, 32, 1314])
    def test_any_other_windows_link_error_is_raised_as_itself(
        self, mocker, tmp_path: Path, winerror: int
    ) -> None:
        """ERROR_ACCESS_DENIED and the like are not "no hard links": no copy is tried."""

        class WindowsLinkError(OSError):
            def __init__(self, windows_error: int) -> None:
                super().__init__(errno.EINVAL, 'refused')
                self.winerror = windows_error

        mocker.patch.object(os, 'link', side_effect=WindowsLinkError(winerror))
        # Patched by object, not by dotted name: a dotted name imports its parts, and nothing may
        # be first imported while the platform is faked
        mocker.patch.object(sys, 'platform', 'win32')
        copied = mocker.patch.object(shutil, 'copyfileobj')
        destination = tmp_path / 'new.txt'

        with pytest.raises(OSError, match='refused'):
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        assert not destination.exists()
        copied.assert_not_called()

    @pytest.mark.parametrize('failure', [errno.ENOENT, errno.EACCES, errno.EIO])
    def test_any_other_link_error_is_raised_as_itself_and_nothing_is_written(
        self, mocker, tmp_path: Path, failure: int
    ) -> None:
        """A missing folder or a refused permission is not "no hard links": no copy is tried."""
        mocker.patch(
            'glitchygames.output_files.os.link', side_effect=OSError(failure, os.strerror(failure))
        )
        copied = mocker.patch('glitchygames.output_files.shutil.copyfileobj')
        destination = tmp_path / 'new.txt'

        with pytest.raises(OSError, match=os.strerror(failure)) as raised:
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        assert raised.value.errno == failure
        assert not destination.exists()
        copied.assert_not_called()
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.parametrize('no_hard_links', [errno.EPERM], indirect=True)
    def test_without_hard_links_a_taken_name_is_refused_and_kept(
        self, no_hard_links, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'taken.txt'
        destination.write_text('mine\n', encoding='utf-8')

        with pytest.raises(FileExistsError):
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        assert destination.read_text(encoding='utf-8') == 'mine\n'
        assert [path.name for path in tmp_path.iterdir()] == ['taken.txt']

    @pytest.mark.parametrize('no_hard_links', [errno.EPERM], indirect=True)
    def test_without_hard_links_a_dangling_symbolic_link_is_refused_and_not_followed(
        self, no_hard_links, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'link.txt'
        target = tmp_path / 'nowhere.txt'
        destination.symlink_to(target)

        with pytest.raises(FileExistsError):
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        assert destination.is_symlink()
        assert not target.exists()

    @pytest.mark.parametrize('no_hard_links', [errno.EPERM], indirect=True)
    def test_without_hard_links_a_dangling_link_is_refused_even_where_exclusive_create_follows_it(
        self, no_hard_links, mocker, tmp_path: Path
    ) -> None:
        """Windows' ``O_EXCL`` follows a dangling symbolic link: the name is looked at first.

        Faked from that contract: ``os.open`` on the dangling link succeeds (and would write
        through it to the target). The refusal must come before it is ever called.
        """
        destination = tmp_path / 'link.txt'
        target = tmp_path / 'nowhere.txt'
        destination.symlink_to(target)
        opened = mocker.patch.object(os, 'open', side_effect=AssertionError('opened the link'))

        with pytest.raises(FileExistsError):
            write_aside_then_replace(
                destination=destination, write=self.write_text('new\n'), replace_existing=False
            )

        opened.assert_not_called()
        assert destination.is_symlink()
        assert not target.exists()

    @pytest.mark.parametrize('no_hard_links', [errno.EPERM], indirect=True)
    def test_without_hard_links_a_copy_that_fails_midway_leaves_nothing_at_the_final_name(
        self, no_hard_links, mocker, tmp_path: Path
    ) -> None:
        """The claimed name is removed by the ``except BaseException`` around the copy.

        The exclusive create is what makes the name this call's own, so removing it cannot take
        someone else's file; the finished aside file is left for ``publish_aside``'s caller.
        """
        destination = tmp_path / 'new.txt'
        aside = tmp_path / 'new.txt.partial'
        aside.write_text('finished\n', encoding='utf-8')

        def copy_part_then_fail(source, target):
            target.write(source.read(3))
            raise OSError(errno.ENOSPC, 'No space left on device')

        mocker.patch(
            'glitchygames.output_files.shutil.copyfileobj', side_effect=copy_part_then_fail
        )

        with pytest.raises(OSError, match='No space left'):
            publish_aside(aside=aside, destination=destination, replace_existing=False)

        assert not destination.exists()
        assert aside.read_text(encoding='utf-8') == 'finished\n'

    @pytest.mark.parametrize('no_hard_links', [errno.EPERM], indirect=True)
    def test_without_hard_links_an_interrupt_during_the_copy_also_removes_the_claimed_name(
        self, no_hard_links, mocker, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'new.txt'
        aside = tmp_path / 'new.txt.partial'
        aside.write_text('finished\n', encoding='utf-8')
        mocker.patch('glitchygames.output_files.shutil.copyfileobj', side_effect=KeyboardInterrupt)

        with pytest.raises(KeyboardInterrupt):
            publish_aside(aside=aside, destination=destination, replace_existing=False)

        assert not destination.exists()

    def test_the_default_still_replaces(self, tmp_path: Path) -> None:
        destination = tmp_path / 'taken.txt'
        destination.write_text('old\n', encoding='utf-8')

        write_aside_then_replace(destination=destination, write=self.write_text('new\n'))

        assert destination.read_text(encoding='utf-8') == 'new\n'


class TestWriteTextWhole:
    """A durable file is replaced whole, synced to the disk, or left as it was."""

    TEXT = 'first line\nsecond line\n'

    def test_a_new_file_holds_the_text(self, tmp_path: Path) -> None:
        destination = tmp_path / 'record.txt'

        write_text_whole(destination=destination, text=self.TEXT)

        assert destination.read_text(encoding='utf-8') == self.TEXT

    def test_the_file_has_the_os_line_ends(self, tmp_path: Path) -> None:
        """CRLF on Windows, LF elsewhere: a person edits the file in their usual text editor."""
        destination = tmp_path / 'record.txt'

        write_text_whole(destination=destination, text=self.TEXT)

        assert destination.read_bytes() == self.TEXT.replace('\n', os.linesep).encode('utf-8')

    def test_a_write_stopped_anywhere_leaves_the_old_text_or_the_new(
        self, mocker, tmp_path: Path
    ) -> None:
        for characters in range(len(self.TEXT) + 1):
            destination = tmp_path / f'{characters}' / 'record.txt'
            destination.parent.mkdir()
            destination.write_text('earlier\n', encoding='utf-8')
            with (
                contextlib.suppress(KeyboardInterrupt),
                cut_writes_short(mocker=mocker, characters=characters),
            ):
                write_text_whole(destination=destination, text=self.TEXT)

            assert destination.read_text(encoding='utf-8') in {'earlier\n', self.TEXT}
            assert [path.name for path in destination.parent.iterdir()] == ['record.txt']

    def test_the_text_is_synced_before_it_replaces_the_file(self, mocker, tmp_path: Path) -> None:
        """A power cut after the write keeps the text (a Pi's SD card, a laptop's battery)."""
        destination = tmp_path / 'record.txt'
        destination.write_text('earlier\n', encoding='utf-8')
        seen_at_sync: list[str] = []
        real_fsync = os.fsync

        def fsync_noting_the_destination(descriptor: int) -> None:
            seen_at_sync.append(destination.read_text(encoding='utf-8'))
            real_fsync(descriptor)

        mocker.patch.object(os, 'fsync', side_effect=fsync_noting_the_destination)

        write_text_whole(destination=destination, text=self.TEXT)

        assert seen_at_sync == ['earlier\n']
        assert destination.read_text(encoding='utf-8') == self.TEXT

    def test_a_directory_destination_raises_and_leaves_no_partial_file(
        self, tmp_path: Path
    ) -> None:
        destination = tmp_path / 'record'
        destination.mkdir()

        with pytest.raises(IsADirectoryError):
            write_text_whole(destination=destination, text=self.TEXT)

        assert sorted(path.name for path in tmp_path.iterdir()) == ['record']
