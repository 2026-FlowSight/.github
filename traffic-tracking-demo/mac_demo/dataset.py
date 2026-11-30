"""Read selected ZIP members from an official dataset without saving the full ZIP."""

import io
import re
import shutil
import zipfile
from contextlib import contextmanager
from pathlib import Path

import requests

CITYFLOW = (
    "https://drive.usercontent.google.com/download"
    "?id=13wNJpS_Oaoe-7y5Dzexg_Ol7bKu1OWuC&export=download&confirm=t"
)


@contextmanager
def open_dataset(local_archive=None):
    if local_archive is not None:
        with zipfile.ZipFile(local_archive) as archive:
            yield None, archive
    else:
        with RemoteZip(CITYFLOW) as remote, zipfile.ZipFile(remote) as archive:
            yield remote, archive


class RemoteZip(io.RawIOBase):
    """File interface for zipfile's directory reads; large members are streamed."""

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.http = requests.Session()
        self.pos = 0
        with self.open_range(0, 0) as response:
            self.size = int(response.headers["Content-Range"].rsplit("/", 1)[-1])

    def open_range(self, start, end):
        # Use a unique query for each range so intermediaries cache it separately.
        response = self.http.get(
            f"{self.url}&span={start}-{end}",
            headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
            stream=True,
            timeout=(20, 90),
        )
        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
        if response.status_code != 206 or not match or match.groups()[:2] != (str(start), str(end)):
            response.close()
            raise OSError(f"Archive host did not honor range {start}-{end}: HTTP {response.status_code}")
        return response

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_CUR:
            offset += self.pos
        elif whence == io.SEEK_END:
            offset += self.size
        if offset < 0:
            raise ValueError("Invalid seek before the start of the archive")
        self.pos = offset
        return self.pos

    def tell(self):
        return self.pos

    def read(self, size=-1):
        size = min(self.size - self.pos, size) if size >= 0 else self.size - self.pos
        if size <= 0:
            return b""
        with self.open_range(self.pos, self.pos + size - 1) as response:
            data = response.content
        if len(data) != size:
            raise OSError(f"Incomplete archive read at byte {self.pos}")
        self.pos += size
        return data

    def close(self):
        self.http.close()
        super().close()


def extract_member(remote, archive, name, output):
    """Extract a ZIP member with CRC validation and an atomic final write."""
    output = Path(output)
    partial = output.with_suffix(output.suffix + ".part")
    try:
        member = archive.getinfo(name)
        if remote is None or not member.compress_size:
            with archive.open(member) as data, partial.open("wb") as file:
                shutil.copyfileobj(data, file, length=2**21)
        else:
            remote.seek(member.header_offset)
            header = remote.read(30)
            if header[:4] != b"PK\x03\x04":
                raise OSError(f"Invalid header of archive member {name}")
            filename_size = int.from_bytes(header[26:28], "little")
            extra_size = int.from_bytes(header[28:30], "little")
            start = member.header_offset + len(header) + filename_size + extra_size
            with remote.open_range(start, start + member.compress_size - 1) as response:
                with zipfile.ZipExtFile(response.raw, "r", member) as data, partial.open("wb") as file:
                    shutil.copyfileobj(data, file, length=2**21)
        partial.replace(output)
    finally:
        partial.unlink(missing_ok=True)
