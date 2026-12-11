"""Conservative cleanup after an interrupted request. Dry-run unless --delete.

Back up the DB and upload directory together first. Only managed UUID WebP files
older than 24 hours and unreferenced by either resource are eligible.
"""
import argparse
import re
import time
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from media import UPLOAD_DIR
from models import Staff, Service


def prune(delete=False):
    with Session(engine) as db:
        referenced = set(db.scalars(select(Staff.photo_url))) | set(db.scalars(select(Service.image_url)))
        candidates = []
        for kind in ('staff', 'services'):
            directory = (UPLOAD_DIR / kind).resolve()
            for file in directory.glob('*.webp'):
                if not re.fullmatch(r'[a-f0-9]{32}\.webp', file.name) or file.is_symlink():
                    continue
                if file.resolve().parent != directory or time.time() - file.stat().st_mtime < 86400:
                    continue
                url = f'/uploads/{kind}/{file.name}'
                if url not in referenced:
                    candidates.append(url)
                    if delete:
                        file.unlink(missing_ok=True)
    print(('Deleted' if delete else 'Would delete'), len(candidates), 'unused images older than 24 hours')
    return candidates


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--delete', action='store_true', help='Delete eligible unused images (default: dry-run)')
    prune(parser.parse_args().delete)
