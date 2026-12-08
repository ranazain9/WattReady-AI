"""Extract bounded text from a PDF on stdin in a short-lived worker process."""

import json
import resource
import sys
from io import BytesIO

from pypdf import PdfReader

PAGE_LIMIT = 12
PAGE_TEXT_LIMIT = 4_000


def main() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    reader = PdfReader(BytesIO(sys.stdin.buffer.read()), strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= PAGE_LIMIT:
        raise ValueError("Unsupported PDF")
    pages = []
    for page in reader.pages:
        text = page.extract_text()
        if len(text) > PAGE_TEXT_LIMIT:
            raise ValueError("Page text exceeds review limit")
        pages.append(text)
    print(json.dumps(pages))


if __name__ == "__main__":
    main()
