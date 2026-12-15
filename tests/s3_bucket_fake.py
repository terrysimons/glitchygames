"""A stand-in for the performance bucket, shared by the performance-data sub-plans 3 to 7.

Built from S3's contract, not from what a caller assumes:

- A put with ``If-None-Match: *`` fails with 412 (``PreconditionFailed``) when the key exists;
  ``put_if_absent`` reports that as False.
- ``ListObjectsV2`` returns at most 1,000 keys a page, in UTF-8 binary order of the key, and a
  continuation token while more remain. ``list_keys`` follows the pages itself (the caller sees
  the whole list, as with ``Boto3RowBucket``), so paging is exercised here: each page is a
  ``list_page`` entry in ``calls``, and a test can count them.
- ``sha256_of`` is the object's stored SHA-256 checksum (hex here; S3 sends it base64), or None
  for a bucket made ``without_checksum`` (an object stored without one: callers compare bytes).
- A ``denied_prefixes`` key answers a get, a HEAD or a put with HTTP 403, as S3 does a role
  without that permission (the write role cannot read ``history/*``). Listing is never denied by
  prefix: the stack grants ``s3:ListBucket`` on the whole bucket.
"""

from __future__ import annotations

import hashlib
from typing import Final

from scripts.performance_store import (
    ACCESS_DENIED_STATUS,
    MissingRowError,
    ResponseDetails,
    StoreRequestError,
)

LIST_PAGE_SIZE: Final = 1000


class RowBucketFake:
    """An in-memory ``RowBucket``.

    Attributes:
        objects: Key to body.
        calls: Every call made, as ``(method name, arguments)``, in order (a denied one too).
        denied_prefixes: Keys under these answer get, HEAD and put with HTTP 403.
        without_checksum: Whether objects hold no SHA-256 checksum (``sha256_of`` answers None).

    """

    def __init__(
        self, *, denied_prefixes: tuple[str, ...] = (), without_checksum: bool = False
    ) -> None:
        """Start with an empty bucket."""
        self.objects: dict[str, bytes] = {}
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.denied_prefixes = denied_prefixes
        self.without_checksum = without_checksum

    def _refuse_if_denied(self, *, operation: str, key: str) -> None:
        """Answer 403 for a key under a denied prefix, as S3 does.

        Raises:
            StoreRequestError: The key is under a denied prefix.

        """
        if key.startswith(self.denied_prefixes):
            raise StoreRequestError(
                operation=operation,
                subject=key,
                reason='AccessDenied',
                details=ResponseDetails(http_status=ACCESS_DENIED_STATUS),
            )

    def put_if_absent(self, *, key: str, body: bytes) -> bool:
        """Store the body unless the key exists (S3's ``If-None-Match: *``).

        Returns:
            True when stored, False when the key already exists (S3's 412).

        """
        self.calls.append(('put_if_absent', {'key': key, 'body': body}))
        self._refuse_if_denied(operation='put', key=key)
        if key in self.objects:
            return False
        self.objects[key] = body
        return True

    def get(self, *, key: str) -> bytes:
        """Return the body.

        Returns:
            The object's bytes.

        Raises:
            MissingRowError: The key does not exist (S3's NoSuchKey).

        """
        self.calls.append(('get', {'key': key}))
        self._refuse_if_denied(operation='get', key=key)
        if key not in self.objects:
            raise MissingRowError(key)
        return self.objects[key]

    def list_keys(self, *, prefix: str) -> list[str]:
        """Return every key under the prefix, following S3's pages of 1,000.

        Returns:
            The keys, sorted.

        """
        keys: list[str] = []
        continuation_token: str | None = None
        while True:
            page, continuation_token = self.list_page(
                prefix=prefix, continuation_token=continuation_token
            )
            keys.extend(page)
            if continuation_token is None:
                return keys

    def list_page(
        self, *, prefix: str, continuation_token: str | None
    ) -> tuple[list[str], str | None]:
        """Return one page of keys (S3's ``ListObjectsV2``).

        The token is the last key of the previous page: S3 tokens are opaque, so a caller
        may only hand back the one it was given.

        Returns:
            The page's keys and the next token (None on the last page).

        """
        self.calls.append((
            'list_page',
            {'prefix': prefix, 'continuation_token': continuation_token},
        ))
        matching = sorted(
            key
            for key in self.objects
            if key.startswith(prefix) and (continuation_token is None or key > continuation_token)
        )
        page = matching[:LIST_PAGE_SIZE]
        more = len(matching) > LIST_PAGE_SIZE
        return page, page[-1] if more else None

    def sha256_of(self, *, key: str) -> str | None:
        """Return the object's stored SHA-256 checksum, hex.

        Returns:
            The checksum, or None for a bucket made ``without_checksum``.

        Raises:
            MissingRowError: The key does not exist (S3's 404 on a HEAD).

        """
        self.calls.append(('sha256_of', {'key': key}))
        self._refuse_if_denied(operation='head', key=key)
        if key not in self.objects:
            raise MissingRowError(key)
        if self.without_checksum:
            return None
        return hashlib.sha256(self.objects[key]).hexdigest()
