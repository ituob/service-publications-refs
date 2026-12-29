import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import fetch_ob_archive as archive


def page(*paths):
    return "\n".join(f'<a href="{path}">Download</a>' for path in paths)


class FetchArchiveTest(unittest.TestCase):
    def test_issue_selection_uses_only_requested_index_entries(self):
        with patch.object(archive, "crawl_catalog") as crawl:
            issues = archive.select_issues(["--issue", "777", "--issue", "778"])
        crawl.assert_not_called()
        self.assertEqual(set(issues), {777, 778})
        self.assertEqual(issues[777]["year"], 2002)
        self.assertEqual(issues[777]["url"], archive.ISSUE_URL.format(no=777, year=2002))

    def test_only_issue_documents_can_suppress_zips(self):
        prefix = "/dms_pub/itu-t/opb/sp/T-SP-OB.777-2002"
        zips = [f"{prefix}-ZIP-{lang}.zip" for lang in "EFS"]
        html = page(
            *zips, zips[0], prefix + "-TOC-HTM-E.htm",
            "/dms_pub/itu-s/opb/gen/S-GEN-CAT.OL-2025-PDF-E.pdf",
            "/dms_pub/itu-t/opb/sp/T-SP-OB.778-2002-MSW-E.doc",
            "/dms_pub/itu-t/opb/sp/T-SP-OB.777-2001-PDF-E.pdf",
            prefix + "/other.pdf",
        )
        self.assertEqual(archive.issue_files(html, 777, 2002), zips)

    def test_any_document_excludes_all_issue_zips(self):
        prefix = "/dms_pub/itu-t/opb/sp/T-SP-OB.776-2002"
        for suffix in ("-MSW-E.doc", "-MSW-F.docx", "-PDF-S.pdf"):
            with self.subTest(suffix=suffix):
                document = prefix + suffix
                html = page(prefix + "-ZIP-E.zip", document, prefix + "-ZIP-S.zip")
                self.assertEqual(archive.issue_files(html, 776, 2002), [document])

    def test_ob_777_manifest_matches_archives(self):
        folder = Path(archive.STAGE) / "T-SP-OB.777-2002"
        with open(archive.manifest_path) as manifest:
            rows = [row for row in map(json.loads, manifest) if row["issue"] == 777]
        expected = [f"T-SP-OB.777-2002-ZIP-{lang}.zip" for lang in "EFS"]
        self.assertCountEqual([row["file"] for row in rows], expected)
        for row in rows:
            path = folder / row["file"]
            self.assertEqual(row["year"], 2002)
            self.assertEqual(row["url"], f"{archive.BASE}/dms_pub/itu-t/opb/sp/{path.name}")
            self.assertEqual(row["bytes"], path.stat().st_size)
            self.assertEqual(row["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            with ZipFile(path) as bulletin:
                self.assertIsNone(bulletin.testzip())


if __name__ == "__main__":
    unittest.main()
