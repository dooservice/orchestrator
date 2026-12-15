"""Restore a vault copy with nothing but the vault: no server, no orchestrator, no database.

Needs Python 3 with boto3, a read-only key to the vault's bucket, and `pg_restore` for a
plain SQL dump or an Odoo zip. Credentials come from the environment, never the command
line: VAULT_ENDPOINT, VAULT_BUCKET, VAULT_ACCESS_KEY, VAULT_SECRET_KEY, VAULT_REGION.

    python3 restore_vault.py list <org-id>/<project>/<environment>/
    python3 restore_vault.py restore copies/<org-id>/<project>/<environment>/<month>/<file>.tar OUT [--odoo-zip]

A copy kept as a zip is already the zip Odoo restores, and is only downloaded. A copy kept
as a dump and a file list gives OUT/base.dump (custom format, for `pg_restore`), OUT/dump.sql
when `pg_restore` is here, and OUT/filestore/, each file checked against its SHA-1 name: the
folder Odoo keeps under filestore/<database>/. `--odoo-zip` packs them into OUT/<file>.zip,
which Odoo's database manager restores.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import zipfile

import boto3
from botocore.config import Config

COPIES_FOLDER = "copies/"
FILES_FOLDER = "files/"
MANIFEST = "manifest.json"
DUMP = "base.dump"
WORKERS = 16


class Vault:
    def __init__(self) -> None:
        self.bucket = os.environ["VAULT_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=os.environ["VAULT_ENDPOINT"],
            aws_access_key_id=os.environ["VAULT_ACCESS_KEY"],
            aws_secret_access_key=os.environ["VAULT_SECRET_KEY"],
            region_name=os.environ.get("VAULT_REGION", "auto"),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def keys(self, prefix: str) -> list[tuple[str, int]]:
        found: list[tuple[str, int]] = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            found += [(entry["Key"], entry["Size"]) for entry in page.get("Contents", [])]
        return found

    def fetch(self, key: str, target: Path) -> None:
        partial = target.with_name(f"{target.name}.part")
        self.client.download_file(self.bucket, key, str(partial))
        partial.replace(target)


class CopyRestore:
    def __init__(self, vault: Vault, key: str, out: Path) -> None:
        self.vault = vault
        self.key = key
        self.out = out
        self.name = key.rsplit("/", 1)[-1]

    def run(self, odoo_zip: bool) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        if self.name.endswith(".zip"):
            self.vault.fetch(self.key, self.out / self.name)
            print(f"{self.out / self.name} is the zip Odoo restores")
            return
        archive = self.out / self.name
        self.vault.fetch(self.key, archive)
        manifest = self.unpack(archive)
        self.bring_files(manifest)
        if shutil.which("pg_restore"):
            subprocess.run(["pg_restore", "-f", str(self.out / "dump.sql"), str(self.out / DUMP)], check=True)
        if odoo_zip:
            self.pack()

    def unpack(self, archive: Path) -> dict:
        with tarfile.open(archive) as packed:
            manifest_file = packed.extractfile(MANIFEST)
            dump_file = packed.extractfile(DUMP)
            if manifest_file is None or dump_file is None:
                raise SystemExit(f"{self.key} holds no {MANIFEST} and {DUMP}")
            manifest = json.loads(manifest_file.read())
            with (self.out / DUMP).open("wb") as handle:
                shutil.copyfileobj(dump_file, handle)
        (self.out / MANIFEST).write_text(json.dumps(manifest, indent=1))
        return manifest

    def files_prefix(self, generation: str) -> str:
        org_id, project, environment = self.key.removeprefix(COPIES_FOLDER).split("/")[:3]
        return f"{FILES_FOLDER}{org_id}/{project}/{environment}/g{generation}/"

    def bring_files(self, manifest: dict) -> None:
        wanted = list(manifest.get("files", {})) if manifest.get("with_filestore") else []
        if not wanted:
            return
        vault = manifest.get("vault") or {}
        if not vault.get("generation"):
            raise SystemExit(f"{self.key} names no vault generation: its files are not in this bucket")
        prefix = self.files_prefix(vault["generation"])
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            failed = [digest for digest in pool.map(lambda digest: self.bring(prefix, digest), wanted) if digest]
        print(f"filestore: {len(wanted) - len(failed)} of {len(wanted)} files in {self.out / 'filestore'}")
        if failed:
            (self.out / "missing.txt").write_text("".join(f"{digest}\n" for digest in failed))
            raise SystemExit(f"{len(failed)} files are missing or damaged: see {self.out / 'missing.txt'}")

    def bring(self, prefix: str, digest: str) -> str:
        """The digest when the file could not be brought back whole, empty when it was."""
        target = self.out / "filestore" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if not target.is_file():
                self.vault.fetch(f"{prefix}{digest[:2]}/{digest}", target)
        except Exception as error:
            print(f"could not fetch {digest}: {error}")
            return digest
        with target.open("rb") as handle:
            whole = hashlib.file_digest(handle, "sha1").hexdigest() == digest
        if not whole:
            target.unlink()
            return digest
        return ""

    def pack(self) -> None:
        sql = self.out / "dump.sql"
        if not sql.is_file():
            raise SystemExit("an Odoo zip needs pg_restore to write dump.sql")
        packed_path = self.out / f"{Path(self.name).stem}.zip"
        with zipfile.ZipFile(packed_path, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as packed:
            packed.write(sql, "dump.sql")
            for path in sorted((self.out / "filestore").rglob("*")):
                if path.is_file():
                    packed.write(path, f"filestore/{path.relative_to(self.out / 'filestore')}", zipfile.ZIP_STORED)
        print(f"{packed_path} is the zip Odoo restores")


class Command:
    @staticmethod
    def main() -> None:
        parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        actions = parser.add_subparsers(dest="action", required=True)
        listing = actions.add_parser("list", help="the copies kept of an environment")
        listing.add_argument("prefix", help="<org-id>/<project>/<environment>/")
        restoring = actions.add_parser("restore", help="bring a copy and its files back to a folder")
        restoring.add_argument("key", help="the copy's key, as `list` shows it")
        restoring.add_argument("out", type=Path)
        restoring.add_argument("--odoo-zip", action="store_true", help="also pack the zip Odoo restores")
        args = parser.parse_args()
        vault = Vault()
        if args.action == "list":
            for key, size in sorted(vault.keys(f"{COPIES_FOLDER}{args.prefix}")):
                print(f"{key}  {size / 1024**2:.1f} MB")
            return
        CopyRestore(vault, args.key, args.out).run(args.odoo_zip)


if __name__ == "__main__":
    Command.main()
